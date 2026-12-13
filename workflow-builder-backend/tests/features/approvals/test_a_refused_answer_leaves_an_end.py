"""An answer that the graph refuses after the run was recorded as going on: the activity log still says how it ended."""

import asyncio

import pytest

from app.features.approvals import approval_resume
from app.features.observability import activity_manager
from app.features.workflow import pause_gate, reviewer_questions
from tests.features.approvals.test_scheduled_runs import SEND
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached
from tests.features.approvals.test_stop_ends_the_question import DELETE, approve
from tests.features.approvals.test_waiting_question_decides import MAIL, asks, call, deep, remove, say  # noqa: F401


@pytest.fixture
def log(fake_db):
    return lambda: [r["event_type"] for r in fake_db.rows("logger_activity") if r["event_type"] != "stream_chunk"]


async def shown_as() -> list[str]:
    return [item.status for item in (await activity_manager.get_live_runs()).data]


@pytest.fixture
def answered_meanwhile(run, monkeypatch):
    """The waiting question is answered by another process just after the check of this answer."""
    async def begin() -> None:
        stale, real, go_on = await run.pause_id(), pause_gate.waiting_pauses, approval_resume.begin
        await run.replace_pause("no")

        async def believes_it_waits(*args):
            return {stale: pause_gate.WaitingPause(stale, {}, False)}

        async def begins(*args):
            monkeypatch.setattr(pause_gate, "waiting_pauses", real)
            return await go_on(*args)

        monkeypatch.setattr(pause_gate, "waiting_pauses", believes_it_waits)
        monkeypatch.setattr(approval_resume, "begin", begins)

    return begin


@pytest.mark.parametrize("plan,last,status", [
    ([SEND, DELETE], "workflow_interrupted", ["to_be_approved"]),  # the next question waits
    ([SEND], "workflow_error", ["error"]),
])
async def test_an_approval(run, rows, work, log, answered_meanwhile, plan, last, status):
    await run.start(*plan)
    await approve(rows()[0])
    await answered_meanwhile()
    assert await work() == [{"status": "out_of_date"}]
    assert run.ran == ["guard_rejected:send_mail"]
    assert log() == ["workflow_started", "workflow_interrupted", "workflow_resumed", last]
    assert await shown_as() == status


async def test_the_next_question_has_its_approval_and_can_be_answered(run, rows, work, answered_meanwhile):
    await run.start(SEND, DELETE)
    await approve(rows()[0])
    await answered_meanwhile()
    await work()
    assert [r["status"] for r in rows()] == ["superseded", "pending"]
    await approve(rows("pending")[0])
    assert (await work())[0]["status"] == "completed" and len(run.ran) == 2


async def test_an_approved_tool_that_is_gone(deep, team, rows, answer, log):  # noqa: F811
    team.says(asks(call("send_mail", "c1", **MAIL)))
    await say()
    remove(team, "send_mail")
    await deep.use()
    assert (await answer())[0] == {"status": "out_of_date"} and team.ran == []
    assert log()[-2:] == ["workflow_resumed", "workflow_error"]


async def test_a_shutdown_at_that_moment(run, rows, work, log, answered_meanwhile, monkeypatch):
    """The process ends while the next question is looked for."""
    await run.start(SEND, DELETE)
    await approve(rows()[0])
    await answered_meanwhile()
    gate, real = Gate(), reviewer_questions.question_left

    async def slow(*args):
        await gate()
        return await real(*args)

    monkeypatch.setattr(reviewer_questions, "question_left", slow)
    task = asyncio.create_task(work())
    await reached(gate)
    task.cancel()
    gate.go.set()
    with pytest.raises(asyncio.CancelledError):
        await ended(task)
    assert log()[-2:] == ["workflow_resumed", "workflow_interrupted"]
