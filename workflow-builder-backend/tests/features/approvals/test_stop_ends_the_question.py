"""After Stop nothing waits any more: no answer runs the old action, and the next message starts normally."""

import asyncio

import pytest
from arq import Retry

from app.dal import logger_activity_dal
from app.features.approvals import approval_manager, approval_resume
from app.features.observability import activity_manager
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import pause_gate, thread_lock, workflow_executor
from app.features.workflow.run_event_stream import request_cancellation
from app.utils.errors import ApprovalOutOfDateError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_nobody_asked import down, first_pass, statuses  # noqa: F401
from tests.features.approvals.test_plans_ask import PLAN, plan  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND, scheduled  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, job, reached, shut_down
from tests.features.approvals.test_true_end import crash

DELETE = ("delete_record", {"id": "7"})


def kinds(fake_db, thread: str = "t-1") -> list[str]:
    return [
        r["event_type"].removeprefix("workflow_") for r in fake_db.rows("logger_activity")
        if r["event_type"].startswith("workflow_") and r["thread_id"] == thread
    ]


async def approve(row) -> None:
    await approval_manager.resolve_approval(row["id"], "approved", None)


async def stop(client, path: str) -> bool:
    body = (await client.post(path)).json()
    return body["terminated"] if "terminated" in body else body["stopped"]


async def check_nothing_waits(run, rows, work) -> None:
    """No approval is open, none can be answered, and nobody is asked again for the stopped action."""
    for row in rows():
        assert not approval_resume.is_open(row)
        with pytest.raises(Exception) as refused:
            await approve(row)
        assert refused.value.status_code == 409
    before, ran = len(rows()), list(run.ran)
    await work()
    await scheduler_loop.repair_cycle()
    assert await pause_gate.reviewer_question(run.thread_id) is None
    run.plan = []
    out = await workflow_executor.execute_workflow("wf-1", "next", thread_id=run.thread_id)
    assert "interrupted" not in out and run.texts[-1] == "next"
    assert len(rows()) == before and run.ran == ran


# -- a run that waits, or that died after it had asked ---------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/runs/r1/terminate", "/threads/t-1/terminate", "/observability/live-runs/t-1/force-stop"])
@pytest.mark.parametrize("crashed", [False, True])
async def test_stop_ends_a_waiting_question_at_once(run, rows, work, client, fake_db, fake_redis, path, crashed):
    run.plan = [SEND]
    await job()
    if crashed:
        crash(fake_db, fake_redis)
    assert await stop(client, path)
    assert statuses(rows) == ["superseded"] and kinds(fake_db).count("terminated") == 1
    if not crashed:
        assert fake_redis.events("r1")[-1]["type"] == "terminated"
    await job(job_try=2)
    assert kinds(fake_db).count("terminated") == 1
    await check_nothing_waits(run, rows, work)


@pytest.mark.parametrize("how", ["route", "retry"])
async def test_stop_ends_the_question_of_a_resumed_run(run, rows, work, client, fake_db, fake_redis, how):
    run.plan = [SEND, DELETE]
    await job()
    first = rows()[0]
    await approve(first)
    await work()
    crash(fake_db, fake_redis)
    run_id = approval_resume.run_id_of(first)
    if how == "route":
        assert await stop(client, f"/runs/{run_id}/terminate")
    else:
        await request_cancellation(run_id)
        assert await work(job_try=2, again=True) == [{"status": "terminated"}]
        assert fake_redis.events(run_id)[-1]["type"] == "terminated"
    assert statuses(rows) == ["approved", "superseded"] and kinds(fake_db)[-1] == "terminated"
    await check_nothing_waits(run, rows, work)
    assert run.ran == ["guard_approved:send_mail"]


async def test_stop_ends_an_answer_that_has_not_begun(run, rows, work, client):
    """The run to stop is then the one that the answer starts."""
    run.plan = [SEND]
    await job()
    await approve(rows()[0])
    assert await stop(client, f"/runs/{approval_resume.run_id_of(rows()[0])}/terminate")
    assert statuses(rows) == ["superseded"]
    await check_nothing_waits(run, rows, work)


@pytest.mark.parametrize("moment", ["asks", "acts"])
async def test_a_running_job_ends_its_question_when_it_is_stopped(run, rows, work, client, fake_db, fake_redis, moment):
    """The thread is busy, so the job does it."""
    run.plan = [SEND]
    if moment == "acts":
        await job()
        await approve(rows()[0])
    gate = run.before["act" if moment == "acts" else "boss"] = Gate()
    run_id = approval_resume.run_id_of(rows()[0]) if moment == "acts" else "r1"
    task = asyncio.create_task(work() if moment == "acts" else job())
    await reached(gate)
    assert await stop(client, f"/runs/{run_id}/terminate")
    await ended(task)
    run.before.clear()
    assert fake_redis.events(run_id)[-1]["type"] == "terminated" and kinds(fake_db).count("terminated") == 1
    await check_nothing_waits(run, rows, work)


async def test_a_question_stored_just_as_the_run_is_stopped_is_ended(run, rows, work, client, fake_db, fake_redis, monkeypatch):
    from tests.features.approvals.test_stop_and_shutdown import slow

    run.plan, gate = [SEND], slow(monkeypatch, approval_manager, "create_approval")
    task = asyncio.create_task(job())
    await reached(gate)
    await stop(client, "/runs/r1/terminate")
    gate.go.set()
    assert (await ended(task))["status"] == "terminated"
    assert fake_redis.events("r1")[-1]["type"] == "terminated" and kinds(fake_db)[-1] == "terminated"
    assert kinds(fake_db).count("terminated") == 1
    await check_nothing_waits(run, rows, work)


async def test_stop_ends_the_question_of_a_scheduled_run(run, scheduled, rows, work, client, fake_db, fake_redis):  # noqa: F811
    run.plan, attempt = [SEND], await scheduled.due()
    await ended(attempt())
    crash(fake_db, fake_redis)
    [run.thread_id] = scheduled.threads()
    assert await stop(client, f"/observability/live-runs/{run.thread_id}/force-stop")
    await ended(attempt(2))
    assert scheduled.records() == ["started", "terminated"]
    await check_nothing_waits(run, rows, work)


async def test_stop_ends_a_question_for_the_sender_too(run, client, fake_db, fake_redis, monkeypatch):
    """The next message must not count as the answer to it."""
    monkeypatch.setattr(pause_gate, "REVIEWER_CHANNELS", frozenset())
    run.plan = [SEND]
    await job()
    crash(fake_db, fake_redis)
    assert await stop(client, "/runs/r1/terminate")
    run.plan = []
    await workflow_executor.execute_workflow("wf-1", "approved", thread_id="t-1")
    assert run.ran == [] and run.texts[-1] == "approved"


# -- standalone agents -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/threads/t-1/terminate", "/observability/live-runs/t-1/force-stop"])
async def test_stop_ends_the_question_of_an_agents_chat(chat, team, rows, work, client, path):  # noqa: F811
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Hello.")
    await chat()
    assert await stop(client, path)
    assert statuses(rows) == ["superseded"]
    assert (await chat("next"))[-1] == "done" and team.ran == [] and len(rows()) == 1


@pytest.mark.parametrize("how", ["route", "retry", "running"])
async def test_stop_ends_the_question_of_a_resumed_agent(chat, team, rows, work, client, fake_redis, how):  # noqa: F811
    team.says(asks(call("send_mail", "c1", to="a@example.com")), asks(call("send_mail", "c2", to="b@example.com")), "Hello.")
    await chat()
    await approve(rows()[0])
    run_id = approval_resume.run_id_of(rows()[0])
    if how == "running":
        gate = team.during["send_mail"] = Gate()
        task = asyncio.create_task(work())
        await reached(gate)
        await stop(client, f"/runs/{run_id}/terminate")
        await ended(task)
        team.model.script.pop(0)
    else:
        await work()
        fake_redis.redis.streams.clear()
        if how == "route":
            await stop(client, f"/runs/{run_id}/terminate")
        else:
            await request_cancellation(run_id)
            assert await work(job_try=2, again=True) == [{"status": "terminated"}]
    assert rows("pending") == [] and len(team.ran) == 1
    count = len(rows())
    assert (await chat("next"))[-1] == "done" and len(team.ran) == 1 and len(rows()) == count


# -- only the run that was stopped ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["route", "retry"])
async def test_stopping_an_old_run_leaves_a_newer_one_alone(run, rows, work, client, fake_db, fake_redis, how):
    gate = run.before["agent"] = Gate()
    lost = asyncio.create_task(job())
    await reached(gate)
    fake_redis.redis.store.pop("thread_run:t-1")
    held = thread_lock._held.pop("t-1")
    run.before.clear()
    run.plan = [SEND]
    await workflow_executor.execute_workflow("wf-1", "newer", thread_id="t-1")
    before = kinds(fake_db)
    if how == "route":
        await stop(client, "/runs/r1/terminate")
    else:
        await request_cancellation("r1")
        assert await job(job_try=2) == {"status": "terminated"}
    assert statuses(rows) == ["pending"] and kinds(fake_db) == before
    await approve(rows()[0])
    await work()
    assert run.ran == ["guard_approved:send_mail"]
    thread_lock._held["t-1"] = held
    await shut_down(lost)


async def test_a_first_run_whose_answer_went_on_is_over(run, rows, work, client, fake_db, fake_redis):
    run.plan = [SEND, DELETE]
    await job()
    await approve(rows()[0])
    await work()
    fake_redis.redis.streams.clear()
    await stop(client, "/runs/r1/terminate")
    assert statuses(rows) == ["approved", "pending"]
    await approve(rows()[1])
    await work()
    assert run.ran == ["guard_approved:send_mail", "guard_approved:delete_record"]


# -- when ending it fails ------------------------------------------------------------------------------------------------------

def breaks_the_end(patch) -> None:
    patch.setattr(approval_manager, "close_for_thread", down)
    patch.setattr(pause_gate, "end_questions", down)


async def test_the_flag_refuses_an_answer_that_is_given_after_the_stop(run, rows, work, client, fake_db, fake_redis, monkeypatch):
    run.plan = [SEND]
    await job()
    with monkeypatch.context() as patch:
        breaks_the_end(patch)
        await stop(client, "/runs/r1/terminate")
        with pytest.raises(ApprovalOutOfDateError):
            await approve(rows()[0])
    await work()
    assert run.ran == []
    await scheduler_loop.repair_cycle()
    with pytest.raises(ApprovalOutOfDateError):
        await approve(rows()[0])
    await check_nothing_waits(run, rows, work)


@pytest.mark.parametrize("moment", ["queued", "has the thread"])
async def test_the_flag_refuses_an_answer_that_was_given_before_the_stop(run, rows, work, client, monkeypatch, moment):
    from tests.features.approvals.test_stop_and_shutdown import slow

    run.plan = [SEND]
    await job()
    await approve(rows()[0])
    with monkeypatch.context() as patch:
        if moment == "queued":
            breaks_the_end(patch)
            await stop(client, "/runs/r1/terminate")
            await work()
        else:
            gate = slow(monkeypatch, approval_resume, "mark_started")
            task = asyncio.create_task(work())
            await reached(gate)
            await stop(client, "/runs/r1/terminate")
            gate.go.set()
            assert (await ended(task))[0]["status"] == "out_of_date"
    assert run.ran == []
    await check_nothing_waits(run, rows, work)


async def test_a_thread_held_by_a_dead_process_is_ended_by_the_next_pass(run, rows, work, client, fake_db, fake_redis):
    """Its key lives for up to a minute, so nobody can do it at once."""
    run.plan = [SEND]
    await job()
    crash(fake_db, fake_redis)
    await fake_redis.redis.set("thread_run:t-1", "dead")
    await stop(client, "/runs/r1/terminate")
    assert statuses(rows) == ["pending"]
    fake_redis.redis.store.pop("thread_run:t-1")
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["superseded"] and kinds(fake_db)[-1] == "terminated"
    await check_nothing_waits(run, rows, work)


# -- 2 to 4 ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("which", ["execute", "resume"])
async def test_a_late_retry_leaves_its_own_plan_alone(plan, team, rows, work, fake_db, fake_redis, which):  # noqa: F811
    """A later job of the same run is at work, and the stream lost the event that says so."""
    mail = {"to": "a@example.com"}
    more = (asks(call("send_mail", "c2", **mail)), "Sent.") if which == "resume" else ("Noted.",)
    team.says("Looked.", asks(call("send_mail", "c1", **mail)), "Sent.", *more)
    await plan()
    for _ in range(2 if which == "resume" else 1):
        if _:
            await plan.go_on()
        fake_redis.redis.streams["run:r1"].pop()
        await approve(rows("pending")[0])
        await work()
    last = fake_redis.jobs[-1]
    gate = Gate()
    from app.features.agents import deep_agent_orchestrator

    real = deep_agent_orchestrator._persist_step_result

    async def persist(*args):
        await gate()
        await real(*args)

    deep_agent_orchestrator._persist_step_result = persist
    try:
        task = asyncio.create_task(worker.run_deep_agent_resume({}, *last.args, **last.kwargs))
        await reached(gate)
        before = plan.types()
        if which == "execute":
            result = await worker.run_deep_agent_execute({"job_try": 2}, "r1", PLAN, "conv-1", "u")
        else:
            older = next(j for j in fake_redis.jobs if j.name == "run_deep_agent_resume" and j is not last)
            result = await worker.run_deep_agent_resume({"job_try": 2}, *older.args, **older.kwargs)
        assert result == {"status": "already_finished"} and plan.types() == before
        gate.go.set()
        assert (await ended(task))["status"] == "completed"
    finally:
        deep_agent_orchestrator._persist_step_result = real
    assert "error" not in plan.types() and plan.status() == "completed"


@pytest.mark.parametrize("job_try", [1, 2, 7])
async def test_a_closed_answer_asks_nobody_whatever_the_try(run, rows, work, fake_db, job_try):
    run.plan = [SEND]
    await job()
    await approve(rows()[0])
    await approval_manager.close_for_thread("t-1", "plan_stopped")
    assert (await work(job_try=job_try))[0]["status"] == "out_of_date"
    assert statuses(rows) == ["superseded"] and run.ran == []


@pytest.mark.parametrize("stopped", [True, False])
async def test_an_unreadable_log_closes_nothing(run, rows, fake_db, fake_redis, monkeypatch, stopped):
    run.plan = [SEND]
    await job()
    crash(fake_db, fake_redis)
    if stopped:
        await request_cancellation("r1")
    before = kinds(fake_db)
    with monkeypatch.context() as patch:
        patch.setattr(logger_activity_dal, "list_activities", down)
        with pytest.raises(Retry):
            await job(job_try=2)
    assert statuses(rows) == ["pending"] and kinds(fake_db) == before
    await job(job_try=3)
    assert statuses(rows) == (["superseded"] if stopped else ["pending"])
    assert kinds(fake_db)[-1] == ("terminated" if stopped else "interrupted")


async def test_an_unreadable_log_ends_no_plan(plan, team, rows, fake_db, fake_redis, monkeypatch):  # noqa: F811
    team.says("Looked.", asks(call("send_mail", "c1", to="a@example.com")))
    await plan()
    fake_redis.redis.streams["run:r1"].pop()
    with monkeypatch.context() as patch:
        patch.setattr(logger_activity_dal, "list_activities", down)
        with pytest.raises(Retry):
            await worker.run_deep_agent_execute({"job_try": 2}, "r1", PLAN, "conv-1", "u")
    assert statuses(rows) == ["pending"] and plan.status() == "executing"
    assert (await worker.run_deep_agent_execute({"job_try": 3}, "r1", PLAN, "conv-1", "u"))["status"] == "restarted"


async def test_force_stop_records_one_stop(run, fake_db):
    run.plan = [SEND]
    await run.start(SEND)
    for _ in range(2):
        await activity_manager.force_stop_run("t-1")
    assert kinds(fake_db).count("terminated") == 1


@pytest.mark.parametrize("why", ["busy", "unreadable"])
async def test_a_retry_that_cannot_end_a_stopped_run_tries_again(run, rows, fake_db, fake_redis, monkeypatch, why):
    run.plan = [SEND]
    await job()
    crash(fake_db, fake_redis)
    await request_cancellation("r1")
    with monkeypatch.context() as patch:
        if why == "busy":
            await fake_redis.redis.set("thread_run:t-1", "dead")
        else:
            patch.setattr("app.features.workflow.stop.owner_of", down)
        with pytest.raises(Retry):
            await job(job_try=2)
    fake_redis.redis.store.pop("thread_run:t-1", None)
    assert statuses(rows) == ["pending"] and kinds(fake_db) == ["started"]
    assert await job(job_try=3) == {"status": "terminated"}
    assert statuses(rows) == ["superseded"] and kinds(fake_db) == ["started", "terminated"]


async def test_the_route_says_that_it_stopped_also_when_the_end_must_wait(run, rows, client, fake_db, fake_redis, monkeypatch):
    run.plan = [SEND]
    await job()
    with monkeypatch.context() as patch:
        patch.setattr("app.features.workflow.stop.owner_of", down)
        assert await stop(client, "/runs/r1/terminate")
    with pytest.raises(ApprovalOutOfDateError):
        await approve(rows()[0])


async def test_a_run_at_work_is_cancelled_even_when_its_thread_cannot_be_read(run, client, monkeypatch):
    from tests.features.approvals.test_stopped_runs import type_stream

    run.before["agent"] = Gate()
    stream = asyncio.create_task(type_stream("go"))
    await reached(run.before["agent"])
    monkeypatch.setattr(pause_gate, "waits", down)
    assert await stop(client, "/threads/t-1/terminate")
    await asyncio.gather(stream, return_exceptions=True)
    assert stream.done()
