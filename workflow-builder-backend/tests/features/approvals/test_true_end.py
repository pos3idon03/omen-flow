"""A late retry keeps what happened on a thread since, one due time is one run, and repairs never hold up schedules."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import deep_agent_conversation_dal, schedule_dal
from app.features.agents import deep_agent_orchestrator
from app.features.approvals import approval_manager, unasked_questions
from app.features.observability import activity_manager
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import checkpoint_pool, pause_gate, reviewer_questions, run_event_stream, run_publisher, workflow_executor
from app.utils.errors import ThreadBusyError, WorkflowCompilationError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_nobody_asked import down, first_pass, not_asked, statuses  # noqa: F401
from tests.features.approvals.test_plans_ask import plan, three_steps  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND, Scheduled, scheduled  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, job, reached, shut_down


def crash(fake_db, fake_redis) -> None:
    """The process died after the question was stored in the checkpoint, before the end of the run was."""
    fake_db.rows("logger_activity").pop()
    fake_redis.redis.streams.clear()


async def live() -> list[str]:
    return [item.status for item in (await activity_manager.get_live_runs()).data]


# -- 1: the retry of a run that crashed ---------------------------------------------------------------------------------

async def test_a_run_completed_since_stays_completed(run, scheduled, rows, fake_db, fake_redis, work):  # noqa: F811
    run.plan, attempt = [SEND], await scheduled.due()
    await ended(attempt())
    crash(fake_db, fake_redis)
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    assert (await work())[0]["status"] == "completed"
    await ended(attempt(2))
    assert scheduled.records() == ["started", "resumed", "completed"] and await live() == []


async def test_a_run_resumed_since_is_left_to_its_resume(run, scheduled, rows, fake_db, fake_redis, work):  # noqa: F811
    run.plan, attempt = [SEND], await scheduled.due()
    await ended(attempt())
    crash(fake_db, fake_redis)
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    gate = run.before["act"] = Gate()
    task = asyncio.create_task(work())
    await reached(gate)
    await ended(attempt(2))
    assert scheduled.records() == ["started", "resumed"]
    gate.go.set()
    await ended(task)
    assert scheduled.records()[-1] == "completed"


async def test_a_retry_before_the_answer_records_that_it_waits(run, scheduled, rows, fake_db, fake_redis, work):  # noqa: F811
    run.plan, attempt = [SEND], await scheduled.due()
    await ended(attempt())
    crash(fake_db, fake_redis)
    await ended(attempt(2))
    assert scheduled.records() == ["started", "interrupted"] and await live() != ["error"]
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    await work()
    assert scheduled.records()[-1] == "completed" and run.ran == ["guard_approved:send_mail"]


@pytest.mark.parametrize("stop_first", [True, False])
async def test_a_stopped_run_stays_stopped(run, scheduled, rows, fake_db, fake_redis, stop_first):  # noqa: F811
    run.plan, attempt = [SEND], await scheduled.due()
    await ended(attempt())
    fake_db.rows("approvals").clear()
    crash(fake_db, fake_redis)
    [thread] = scheduled.threads()
    if stop_first:
        await activity_manager.force_stop_run(thread)
        await ended(attempt(2))
        assert scheduled.records() == ["started", "terminated"]
    else:
        await ended(attempt(2))
        await activity_manager.force_stop_run(thread)
    await scheduler_loop.repair_cycle()
    assert rows() == [] and await live() == []


async def test_an_error_after_the_stop_does_not_undo_it(run, rows, monkeypatch):
    await not_asked(run, monkeypatch)
    await activity_manager.log_event(thread_id="t-1", event_type="workflow_terminated")  # the question is left
    await activity_manager.log_event(thread_id="t-1", event_type="workflow_error")
    await scheduler_loop.repair_cycle()
    assert rows() == []
    await activity_manager.log_event(thread_id="t-1", event_type="workflow_resumed")
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["pending"]


async def test_a_run_of_the_app_keeps_what_the_next_message_did(run, fake_db, fake_redis):
    gate = run.before["agent"] = Gate()
    lost = asyncio.create_task(job())
    await reached(gate)
    fake_redis.redis.store.pop("thread_run:t-1")
    from app.features.workflow import thread_lock

    held = thread_lock._held.pop("t-1")
    run.before.clear()
    await workflow_executor.execute_workflow("wf-1", "next", thread_id="t-1")
    kinds = [r["event_type"] for r in fake_db.rows("logger_activity")]
    assert await ended(asyncio.create_task(job(job_try=2))) == {"status": "restarted"}
    assert [r["event_type"] for r in fake_db.rows("logger_activity")] == kinds and kinds[-1] == "workflow_completed"
    thread_lock._held["t-1"] = held
    await shut_down(lost)


async def test_a_stop_after_the_crash_is_recorded_as_one(run, rows, fake_db, fake_redis, monkeypatch):
    run.plan = [SEND]
    with monkeypatch.context() as patch:
        patch.setattr(approval_manager, "create_approval", down)
        await job()
    crash(fake_db, fake_redis)
    await run_event_stream.request_cancellation("r1")
    assert await job(job_try=2) == {"status": "terminated"}
    assert fake_db.rows("logger_activity")[-1]["event_type"] == "workflow_terminated"
    assert fake_redis.events("r1")[-1]["type"] == "terminated"
    await scheduler_loop.repair_cycle()
    assert rows() == []


async def test_a_shutdown_is_not_recorded_as_a_stop(run, rows, fake_db, fake_redis, monkeypatch):
    """The question was stored, but it could not be asked or even checked as the worker went down."""
    run.plan, gate, real = [SEND], Gate(), activity_manager.log_event

    async def log(**fields):
        if fields.get("node_name") == "__interrupt__":
            await gate()
        await real(**fields)

    monkeypatch.setattr(activity_manager, "log_event", log)
    task = asyncio.create_task(job())
    await reached(gate)
    with monkeypatch.context() as patch:
        patch.setattr(reviewer_questions, "ensure_reviewer_asked", down)
        patch.setattr(approval_manager, "create_approval", down)
        await shut_down(task)
        await job(job_try=2)
    assert rows() == []
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["pending"]


# -- 2: the pass and its task --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["missing", "fails"])
async def test_a_pass_ends_when_the_checkpoints_cannot_be_read(run, rows, fake_db, monkeypatch, how):
    await not_asked(run, monkeypatch)
    fake_db.rows("logger_activity").extend(
        {"id": str(n), "thread_id": f"x-{n}", "event_type": "workflow_started",
         "created_at": datetime.now(UTC).isoformat()} for n in range(5)
    )
    looked, real = [], pause_gate.reviewer_question

    async def look(thread_id):
        looked.append(thread_id)
        return await down()

    async def missing():
        return None

    with monkeypatch.context() as patch:
        patch.setattr(pause_gate, "reviewer_question", look)
        if how == "missing":
            patch.setattr(checkpoint_pool, "get_async_postgres_saver", missing)
        await scheduler_loop.repair_cycle()
        assert len(looked) == (0 if how == "missing" else 1)
    assert pause_gate.reviewer_question is real
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["pending"]


async def test_a_pass_has_a_time_limit(run, rows, monkeypatch):
    await not_asked(run, monkeypatch)
    monkeypatch.setattr(unasked_questions, "PASS_SECONDS", 0.05)
    with monkeypatch.context() as patch:
        async def silent(thread_id):
            await asyncio.Event().wait()

        patch.setattr(pause_gate, "reviewer_question", silent)
        await ended(asyncio.create_task(scheduler_loop.repair_cycle()))


async def test_the_limit_does_not_cut_a_question_in_two(run, rows, slack_api, monkeypatch):
    """The approval and its Slack message belong together."""
    await not_asked(run, monkeypatch)
    monkeypatch.setattr(unasked_questions, "PASS_SECONDS", 0.05)
    from app.features.channels import slack_approval

    real = slack_approval.send_approval_message

    async def slowly(**kwargs):
        await asyncio.sleep(0.2)
        return await real(**kwargs)

    monkeypatch.setattr(slack_approval, "send_approval_message", slowly)
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["pending"] and len(slack_api.posts) == 1


async def test_repairs_do_not_hold_up_schedules_and_survive_errors(monkeypatch):
    monkeypatch.setattr(scheduler_loop, "POLL_INTERVAL_SECONDS", 0.01)
    schedules, repairs = [], []

    async def cycle():
        schedules.append(1)
        if len(schedules) == 1:
            raise RuntimeError("purple elephant")

    async def repair():
        repairs.append(1)
        if len(repairs) == 1:
            raise RuntimeError("purple elephant")
        await asyncio.Event().wait()

    monkeypatch.setattr(scheduler_loop, "run_cycle", cycle)
    monkeypatch.setattr(scheduler_loop, "repair_cycle", repair)
    tasks = scheduler_loop.start()
    await asyncio.sleep(0.3)
    assert len(repairs) == 2 and len(schedules) > 4
    await scheduler_loop.stop(tasks)
    assert all(task.done() for task in tasks)
    count = len(schedules)
    await asyncio.sleep(0.05)
    assert len(schedules) == count


async def test_finished_threads_are_read_once(run, rows, fake_db, monkeypatch):
    await run.start()  # asks nothing
    for event in fake_db.rows("logger_activity"):
        event["created_at"] = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    looked, real = [], pause_gate.reviewer_question

    async def look(thread_id):
        looked.append(thread_id)
        return await real(thread_id)

    monkeypatch.setattr(pause_gate, "reviewer_question", look)
    for _ in range(3):
        await scheduler_loop.repair_cycle()
    assert looked == ["t-1"]
    await not_asked(run, monkeypatch)  # the next message of the same conversation
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["pending"]


# -- 3: one due time, one run --------------------------------------------------------------------------------------------

def now_due(fake_db, at: datetime | None = None) -> None:
    at = at or datetime.now(UTC) - timedelta(minutes=1)
    fake_db.rows("workflow_schedules")[0]["next_run_at"] = at.isoformat()


async def test_a_due_time_that_could_not_be_marked_is_queued_once(run, scheduled, fake_db, fake_redis, monkeypatch):  # noqa: F811
    now_due(fake_db)
    with monkeypatch.context() as patch:
        patch.setattr(schedule_dal, "mark_executed", down)
        await scheduler_loop.run_cycle()
        await scheduler_loop.run_cycle()
    assert len(fake_redis.jobs) == 1
    await scheduler_loop.run_cycle()
    assert len(fake_redis.jobs) == 1
    assert fake_db.rows("workflow_schedules")[0]["next_run_at"] > datetime.now(UTC).isoformat()


async def test_two_schedulers_queue_a_due_time_once(scheduled, fake_db, fake_redis, monkeypatch):  # noqa: F811
    now_due(fake_db)
    due = [dict(row) for row in await schedule_dal.get_due_schedules()]

    async def same():
        return due

    monkeypatch.setattr(schedule_dal, "get_due_schedules", same)
    await scheduler_loop.run_cycle()
    await scheduler_loop.run_cycle()
    assert len(fake_redis.jobs) == 1


async def test_a_due_time_does_not_run_again_when_its_result_is_forgotten(run, scheduled, fake_db, fake_redis, monkeypatch):  # noqa: F811
    """arq keeps the result for an hour. After that the same id is free, and the schedule may still not be marked."""
    at = datetime.now(UTC) - timedelta(minutes=1)
    monkeypatch.setattr(schedule_dal, "mark_executed", down)

    async def due_job():
        now_due(fake_db, at)
        await scheduler_loop.run_cycle()
        return fake_redis.jobs[-1]

    for _ in range(2):
        queued = await due_job()
        await worker.run_scheduled_workflow({"job_id": queued.job_id, "job_try": 1}, *queued.args)
        fake_redis.jobs.clear()
        fake_redis.redis.pass_time(2)
    assert run.texts == ["go"] and scheduled.records() == ["started", "completed"]


async def test_each_due_time_has_a_thread_of_its_own(run, scheduled, fake_db, fake_redis):  # noqa: F811
    for minutes in (3, 2, 1):
        now_due(fake_db, datetime.now(UTC) - timedelta(minutes=minutes))
        await scheduler_loop.run_cycle()
    assert len({j.job_id for j in fake_redis.jobs}) == 3
    for queued in fake_redis.jobs:
        await worker.run_scheduled_workflow({"job_id": queued.job_id, "job_try": 1}, *queued.args)
    assert run.texts == ["go"] * 3 and len(scheduled.threads()) == 3


async def test_run_now_works_twice_in_a_row(run, client, fake_db, fake_redis):
    """There is no "run now" for a schedule: the app sends a message to the workflow."""
    for _ in range(2):
        response = await client.post("/runs/start", json={"workflow_id": "wf-1", "message": "go"})
        assert response.status_code == 200, response.text
        queued = fake_redis.jobs[-1]
        await worker.run_user_workflow({"job_try": 1}, *queued.args, **queued.kwargs)
    assert run.texts == ["go", "go"] and len({r["thread_id"] for r in fake_db.rows("logger_activity")}) == 2


# -- 4: the retry of a plan job ------------------------------------------------------------------------------------------

async def test_a_plan_that_went_on_is_not_failed_by_an_older_job(plan, team, rows, answer, fake_db, fake_redis):  # noqa: F811
    mail = {"to": "a@example.com"}
    three_steps(team, "Mail sent.", asks(call("send_mail", "c2", **mail)), "Sent again.")
    await plan()
    await answer()
    await plan.go_on()  # the third step waits now
    await answer()
    last = fake_redis.jobs[-1]
    gate = Gate()
    real = deep_agent_orchestrator._update_conversation_status

    async def update(*args):
        await real(*args)
        if args[-1] == "completed":
            await gate()

    deep_agent_orchestrator._update_conversation_status = update
    try:
        working = asyncio.create_task(worker.run_deep_agent_resume({}, *last.args, **last.kwargs))
        await reached(gate)
        fake_redis.redis.streams["run:r1"].pop()  # the last job has reported its step, not the end
        older = next(j for j in fake_redis.jobs if j.name == "run_deep_agent_resume" and j is not last)
        assert await worker.run_deep_agent_resume({"job_try": 2}, *older.args, **older.kwargs) == {"status": "already_finished"}
        args = ("r1", {"steps": []}, "conv-1", "u")
        assert await worker.run_deep_agent_execute({"job_try": 2}, *args) == {"status": "already_finished"}
        assert plan.status() == "completed"
        gate.go.set()
        await ended(working)
    finally:
        deep_agent_orchestrator._update_conversation_status = real
    assert "error" not in plan.types() and plan.status() == "completed"


async def test_a_job_that_handed_the_plan_over_is_done(plan, team, answer, fake_db, fake_redis):  # noqa: F811
    """The stream alone says so: the newer job's start could not be logged."""
    three_steps(team, "Mail sent.", asks(call("send_mail", "c2", to="a@example.com")), "Sent again.")
    await plan()
    await answer()
    await plan.go_on()
    await answer()
    await run_publisher.publish_event("r1", {"type": "tool_result", "name": "x", "step": 3})
    fake_db.rows("logger_activity").clear()
    older = next(j for j in fake_redis.jobs if j.name == "run_deep_agent_resume")
    assert await worker.run_deep_agent_resume({"job_try": 2}, *older.args, **older.kwargs) == {"status": "already_finished"}
    args = ("r1", {"steps": []}, "conv-1", "u")
    assert await worker.run_deep_agent_execute({"job_try": 2}, *args) == {"status": "already_finished"}
    assert plan.status() == "executing"


async def test_a_plan_that_ended_hours_ago_is_not_failed(plan, team, answer, fake_redis):  # noqa: F811
    three_steps(team)
    await plan()
    await answer()
    await plan.go_on()
    fake_redis.redis.pass_time(2)
    assert await run_event_stream.get_run_status("r1") is None
    args = ("r1", {"steps": []}, "conv-1", "u")
    assert await worker.run_deep_agent_execute({"job_try": 2}, *args) == {"status": "already_finished"}
    assert plan.status() == "completed" and plan.events() == []


# -- 5 to 7 --------------------------------------------------------------------------------------------------------------

async def test_nobody_is_asked_for_a_workflow_without_nodes(run, rows, work, slack_api, monkeypatch):
    await run.start(SEND)

    async def empty(workflow_id):
        raise WorkflowCompilationError("Workflow has no nodes")

    monkeypatch.setattr(workflow_executor, "_get_or_compile", empty)
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    assert (await work())[0]["status"] == "out_of_date"
    for _ in range(3):
        await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["superseded"] and len(slack_api.posts) == 1


@pytest.mark.parametrize("error", [ConnectionError("down"), ThreadBusyError()])
async def test_a_scheduled_run_that_cannot_begin_is_recorded(run, scheduled, monkeypatch, error):  # noqa: F811
    async def fails(*args):
        raise error

    monkeypatch.setattr(workflow_executor, "_get_or_compile", fails)
    assert (await ended((await scheduled.due())()))["status"] == "error"
    assert scheduled.records() == ["error"] and len(scheduled.threads()) == 1


async def test_a_scheduled_run_without_redis_is_recorded(run, scheduled, fake_redis, monkeypatch):  # noqa: F811
    attempt = await scheduled.due()
    monkeypatch.setattr(fake_redis.redis, "set", down)
    monkeypatch.setattr(fake_redis.redis, "xadd", down)
    assert (await ended(attempt()))["status"] == "error"
    assert scheduled.records() == ["error"]


async def test_redis_failing_at_the_end_does_not_undo_it(run, scheduled, fake_redis, monkeypatch):  # noqa: F811
    attempt = await scheduled.due()
    monkeypatch.setattr(fake_redis.redis, "xadd", down)
    await ended(attempt())
    assert scheduled.records() == ["started", "completed"]


async def test_the_words_of_a_scheduled_run_are_not_logged(run, scheduled, caplog, monkeypatch):  # noqa: F811
    async def fails(*args):
        raise RuntimeError("purple elephant")

    monkeypatch.setattr(workflow_executor, "_get_or_compile", fails)
    await ended((await scheduled.due())())
    assert "purple elephant" not in caplog.text
    record = logging.LogRecord("arq.worker", logging.INFO, "", 0, "%6.2fs → %s(%s)%s",
                               (0.1, "scheduled:s-1:x:run_scheduled_workflow", "'wf-1', 'my secret'", ""), None)
    worker._HideTriggerArguments().filter(record)
    assert "my secret" not in record.getMessage()


async def test_a_message_that_is_not_saved_is_not_logged(fake_db, caplog, monkeypatch):
    async def refused(data):
        raise RuntimeError("Failing row contains (purple elephant)")

    monkeypatch.setattr(deep_agent_conversation_dal, "save_message", refused)
    await deep_agent_orchestrator._persist_message("conv-1", "user", "purple elephant")
    assert "purple elephant" not in caplog.text and "RuntimeError" in caplog.text
