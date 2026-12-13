"""The scheduler asks for a run that waits for a reviewer whom nobody asked. A stopped answer never comes back."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import approval_dal
from app.features.approvals import approval_manager, approval_resume
from app.features.observability import activity_manager
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import pause_gate, reviewer_questions, stop, thread_lock, workflow_executor
from app.features.workflow.run_event_stream import request_cancellation
from app.utils.errors import ThreadBusyError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_plans_ask import plan, three_steps  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import ended, reached, slow

SEND = ("send_mail", {"to": "a@example.com"})


@pytest.fixture(autouse=True)
def first_pass(monkeypatch):
    """Each test begins where the process does."""
    from app.features.approvals import unasked_questions

    monkeypatch.setattr(unasked_questions, "_WALKS", unasked_questions.new_walks())


async def down(*args, **kwargs):
    raise ConnectionError("down")


async def nothing(*args, **kwargs):
    return None


async def not_asked(run, monkeypatch) -> None:
    """The run pauses for its reviewer while approvals cannot be stored."""
    with monkeypatch.context() as patch:
        patch.setattr(approval_manager, "create_approval", down)
        await run.start(SEND)


def statuses(rows) -> list[str]:
    return [r["status"] for r in rows()]


# -- who is asked -------------------------------------------------------------------------------------------------------

async def test_a_question_without_an_approval_is_asked_once(run, rows, slack_api, work, monkeypatch):
    await not_asked(run, monkeypatch)
    assert rows() == [] and slack_api.posts == []
    await scheduler_loop.repair_cycle()
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["pending"] and len(slack_api.posts) == 1 and run.texts == ["go"]
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    await scheduler_loop.repair_cycle()
    await work()
    await scheduler_loop.repair_cycle()
    assert run.ran == ["guard_approved:send_mail"] and statuses(rows) == ["approved"]


async def test_a_failure_to_ask_is_tried_again(run, rows, slack_api, monkeypatch):
    await not_asked(run, monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(approval_manager, "create_approval", down)
        await scheduler_loop.repair_cycle()
    assert rows() == []
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["pending"] and len(slack_api.posts) == 1


async def test_an_answer_given_up_before_asking_failed_is_asked_again(run, rows, slack_api, work, fake_db, monkeypatch):
    """The run began long ago, so only the approval says that there is something to look at."""
    await run.start(SEND)
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    with monkeypatch.context() as patch:
        patch.setattr(workflow_executor, "_get_or_compile", down)
        patch.setattr(approval_manager, "create_approval", down)
        assert (await work())[0]["status"] == "error"
    assert statuses(rows) == ["approved"] and "resume_given_up_at" in rows()[0]["metadata"]
    fake_db.rows("logger_activity").clear()
    await scheduler_loop.repair_cycle()
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["approved", "pending"] and len(slack_api.posts) == 2


async def test_a_standalone_agent_is_asked_for_again(agents, team, rows, work, slack, slack_channel, monkeypatch):
    from app.features.workflow import agent_tester

    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Sent.")
    async for _ in agent_tester.run_standalone_agent_stream("a-1", "go", thread_id="t-1"):
        pass
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    with monkeypatch.context() as patch:
        patch.setattr(agent_tester, "create_agent_node", down)
        patch.setattr(approval_manager, "create_approval", down)
        await work()
    assert statuses(rows) == ["approved"] and team.ran == []
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["approved", "pending"]


# -- who is not ---------------------------------------------------------------------------------------------------------

async def test_nobody_is_asked_for_a_run_at_work(run, rows, monkeypatch):
    await not_asked(run, monkeypatch)
    async with thread_lock.hold("t-1"):
        await scheduler_loop.repair_cycle()
    assert rows() == []


async def test_nobody_is_asked_for_a_stopped_run(run, rows, monkeypatch):
    await not_asked(run, monkeypatch)
    await activity_manager.force_stop_run("t-1")
    await scheduler_loop.repair_cycle()
    assert rows() == []


async def test_nobody_is_asked_for_a_deleted_workflow(run, rows, fake_db, caplog, monkeypatch):
    await not_asked(run, monkeypatch)
    fake_db.rows("workflows").clear()
    caplog.clear()
    await scheduler_loop.repair_cycle()
    assert rows() == [] and [r for r in caplog.records if r.levelname in ("WARNING", "ERROR")] == []


async def test_nobody_is_asked_what_the_sender_is_asked(run, rows, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(pause_gate, "REVIEWER_CHANNELS", frozenset())
        await run.start(SEND)
        await scheduler_loop.repair_cycle()
    assert rows() == []


@pytest.mark.parametrize("how", ["failed", "stopped"])
async def test_nobody_is_asked_for_a_plan_that_has_ended(plan, team, rows, client, work, monkeypatch, how):  # noqa: F811
    """An approval of the plan is there, so its thread is looked at."""
    three_steps(team)
    await plan()
    if how == "stopped":
        await client.post("/deep-agent/runs/r1/terminate")
    else:
        from app.features.agents import deep_agent_orchestrator

        await deep_agent_orchestrator.record_interrupted_resume("r1", "conv-1", "u", None, "cut off")
    rows()[0]["resolved_at"] = datetime.now(UTC).isoformat()
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["superseded"]


# -- how much is looked at ----------------------------------------------------------------------------------------------

async def test_a_pass_looks_at_a_few_threads_and_comes_to_all(run, rows, fake_db, monkeypatch):
    from app.features.approvals import unasked_questions

    await not_asked(run, monkeypatch)
    many = unasked_questions.BATCH * 3
    began = datetime.now(UTC) - timedelta(hours=1)
    fake_db.rows("logger_activity")[:0] = [
        {"id": str(n), "thread_id": f"old-{n}", "event_type": "workflow_started",
         "created_at": (began + timedelta(seconds=n)).isoformat()}
        for n in range(many)
    ]
    looked, real = [], pause_gate.reviewer_question

    async def look(thread_id):
        looked.append(thread_id)
        return await real(thread_id)

    monkeypatch.setattr(pause_gate, "reviewer_question", look)
    for _ in range(3):
        looked.clear()
        await scheduler_loop.repair_cycle()
        assert 0 < len(looked) <= unasked_questions.BATCH and rows() == []
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["pending"]


async def test_what_is_too_old_is_left_alone(run, rows, fake_db, monkeypatch):
    from app.features.approvals import unasked_questions

    await not_asked(run, monkeypatch)
    for event in fake_db.rows("logger_activity"):
        event["created_at"] = (datetime.now(UTC) - unasked_questions.LOOK_BACK * 2).isoformat()
    await scheduler_loop.repair_cycle()
    assert rows() == []


async def test_one_failure_does_not_stop_the_others(run, rows, fake_db, monkeypatch):
    await not_asked(run, monkeypatch)
    fake_db.rows("logger_activity").insert(0, {
        "id": "x", "thread_id": "broken", "event_type": "workflow_started",
        "created_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
    })
    real = pause_gate.reviewer_question

    async def look(thread_id):
        if thread_id == "broken":
            raise ValueError("unreadable")
        return await real(thread_id)

    monkeypatch.setattr(pause_gate, "reviewer_question", look)
    monkeypatch.setattr(approval_dal, "list_resolved", down)
    monkeypatch.setattr(approval_resume, "requeue_lost_resumes", down)
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["pending"]


# -- a stopped answer ---------------------------------------------------------------------------------------------------

def make_old(rows, fake_redis) -> None:
    """As if the job of the answer had been forgotten since."""
    fake_redis.jobs.clear()
    rows()[0]["resolved_at"] = (datetime.now(UTC) - approval_resume.REQUEUE_AFTER * 2).isoformat()


async def stop_the_answer(run, rows, work, monkeypatch) -> asyncio.Task:
    """Stop is pressed after the reviewer's answer, before anything ran for it."""
    await run.start(SEND)
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    gate = slow(monkeypatch, approval_resume, "mark_started")
    task = asyncio.create_task(work())
    await reached(gate)
    await request_cancellation(approval_resume.run_id_of(rows()[0]))
    return task


async def test_a_stopped_answer_is_closed_when_nobody_can_be_asked(run, rows, work, fake_redis, monkeypatch):
    """Here the thread has a new run, so the question cannot be asked again now."""
    real = thread_lock.hold

    def busy(thread_id, **of_a_run):
        if not of_a_run:
            raise ThreadBusyError()
        return real(thread_id, **of_a_run)

    monkeypatch.setattr(thread_lock, "hold", busy)
    assert (await ended(await stop_the_answer(run, rows, work, monkeypatch)))[0]["status"] == "terminated"
    assert not approval_resume.is_open(rows()[0])
    make_old(rows, fake_redis)
    assert await approval_resume.requeue_lost_resumes() == 0 and fake_redis.jobs == []


@pytest.mark.parametrize("queued", [True, False])
async def test_the_sweep_gives_a_stopped_answer_up(run, rows, work, fake_redis, monkeypatch, queued):
    """The worker died before it could."""
    with monkeypatch.context() as patch:
        patch.setattr(approval_resume, "give_up_unstarted", nothing)
        patch.setattr(reviewer_questions, "ask_reviewer_again", nothing)
        patch.setattr(stop, "stop_run", nothing)
        patch.setattr(stop, "end_if_stopped", nothing)
        await ended(await stop_the_answer(run, rows, work, monkeypatch))
    make_old(rows, fake_redis)
    if not queued:
        rows()[0]["metadata"].pop("resume_queued_at")
    assert await approval_resume.requeue_lost_resumes() == 0
    assert fake_redis.jobs == [] and "resume_given_up_at" in rows()[0]["metadata"]
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["approved"] and run.ran == [] and not (await run.state()).interrupts


async def test_an_answer_that_had_begun_is_not_given_up(run, rows, work, fake_redis, monkeypatch):
    await run.start(SEND)
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    await work()
    await approval_resume.give_up_unstarted(rows()[0]["id"])
    assert "resume_given_up_at" not in rows()[0]["metadata"]
