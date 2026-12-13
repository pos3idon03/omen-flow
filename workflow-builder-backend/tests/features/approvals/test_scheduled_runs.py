"""A scheduled run that had begun is never repeated, and each one ends on record."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.features.approvals import approval_manager
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import reviewer_questions, workflow_executor
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached, shut_down, slow

SEND = ("send_mail", {"to": "a@example.com"})


class Scheduled:
    """The schedule of ``wf-1``: ``due()`` queues its next job, and each call of the job is one try."""

    def __init__(self, fake_db, fake_redis) -> None:
        self.db, self.redis = fake_db, fake_redis
        fake_db.seed("workflow_schedules", {
            "id": "s-1", "workflow_id": "wf-1", "enabled": True, "interval_preset": "1h", "prompt": "go",
        })

    async def due(self):
        ago = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
        self.db.rows("workflow_schedules")[0]["next_run_at"] = ago
        await scheduler_loop.run_cycle()
        job = self.redis.jobs[-1]
        assert job.name == "run_scheduled_workflow"

        def attempt(number: int = 1):
            ctx = {"job_id": job.job_id, "job_try": number}
            return asyncio.create_task(worker.run_scheduled_workflow(ctx, *job.args, **job.kwargs))

        return attempt

    def records(self) -> list[str]:
        """How the runs began and ended in Live Runs, which takes the last one of a thread."""
        return [
            r["event_type"].removeprefix("workflow_") for r in self.db.rows("logger_activity")
            if r["event_type"].startswith("workflow_")
        ]

    def threads(self) -> set[str]:
        return {r["thread_id"] for r in self.db.rows("logger_activity")}


@pytest.fixture
def scheduled(run, fake_db, fake_redis):
    return Scheduled(fake_db, fake_redis)


async def test_one_that_had_not_begun_runs_again(run, scheduled, rows, monkeypatch):
    gate, attempt = slow(monkeypatch, workflow_executor, "retrieve_soul_context"), await scheduled.due()
    task = attempt()
    await reached(gate)
    await shut_down(task)
    assert run.texts == []
    assert "response" in await ended(attempt(2))
    assert run.texts == ["go"] and scheduled.records() == ["started", "completed"] and rows() == []


async def test_one_that_had_begun_is_recorded_and_the_next_one_runs(run, scheduled, rows, fake_redis):
    run.before["agent"] = Gate()
    attempt = await scheduled.due()
    task = attempt()
    await reached(run.before["agent"])
    await shut_down(task)
    run.before.clear()
    assert await ended(attempt(2)) == {"status": "restarted"}
    assert await ended(attempt(3)) == {"status": "already_finished"}
    assert run.texts == ["go"] and scheduled.records() == ["started", "error"] and rows() == []
    assert len(scheduled.threads()) == 1 and len(fake_redis.jobs) == 1
    assert "response" in await ended((await scheduled.due())())
    assert run.texts == ["go", "go"] and scheduled.records()[2:] == ["started", "completed"]


async def test_after_a_crash_nothing_is_repeated(run, scheduled, fake_redis):
    """The process is gone: nothing was cancelled, and nothing was recorded."""
    run.before["agent"] = Gate()
    attempt = await scheduled.due()
    lost = attempt()
    await reached(run.before["agent"])
    assert await ended(attempt(2)) == {"status": "restarted"}
    assert run.texts == ["go"] and scheduled.records() == ["started", "error"]
    await shut_down(lost)


async def test_a_question_that_a_crash_left_can_still_be_answered(run, scheduled, rows, fake_db, fake_redis, work):
    """Its approval was stored, its end was not."""
    run.plan, attempt = [SEND], await scheduled.due()
    await ended(attempt())
    fake_db.rows("logger_activity").pop()
    fake_redis.redis.streams.clear()
    assert await ended(attempt(2)) == {"status": "restarted"}
    assert run.texts == ["go"] and [r["status"] for r in rows()] == ["pending"]
    await approval_manager.resolve_approval(rows()[0]["id"], "approved", None)
    await work()
    assert run.ran == ["guard_approved:send_mail"]


async def test_a_question_that_a_crash_left_without_an_approval_is_asked(
    run, scheduled, rows, fake_db, fake_redis, slack_api,
):
    run.plan, attempt = [SEND], await scheduled.due()
    await ended(attempt())
    fake_db.rows("approvals").clear()
    slack_api.requests.clear()
    fake_db.rows("logger_activity").pop()
    fake_redis.redis.streams.clear()
    assert await ended(attempt(2)) == {"status": "restarted"}
    await scheduler_loop.repair_cycle()
    await scheduler_loop.repair_cycle()
    assert [r["status"] for r in rows()] == ["pending"] and len(slack_api.posts) == 1 and run.texts == ["go"]


@pytest.mark.parametrize("moment", ["asks", "has asked"])
async def test_a_shutdown_as_it_asks_keeps_the_question(run, scheduled, rows, monkeypatch, moment):
    run.plan = [SEND]
    gate = slow(monkeypatch, *(
        (approval_manager, "create_approval") if moment == "asks" else (workflow_executor, "delete_leftovers")
    ))
    attempt = await scheduled.due()
    task = attempt()
    await reached(gate)
    task.cancel()
    await asyncio.sleep(0.02)
    gate.go.set()
    with pytest.raises(asyncio.CancelledError):
        await ended(task)
    assert await ended(attempt(2)) == {"status": "already_finished"}
    assert [r["status"] for r in rows()] == ["pending"] and run.texts == ["go"]
    assert scheduled.records() == ["started", "interrupted"]


async def test_a_shutdown_during_the_step_that_asked_keeps_the_question(run, scheduled, rows, monkeypatch):
    """The question is in the checkpoint, and the graph has not told its caller yet."""
    run.plan, gate = [SEND], slow(monkeypatch, reviewer_questions, "check_interrupt")
    attempt = await scheduled.due()
    task = attempt()
    await reached(gate)
    await shut_down(task)
    assert await ended(attempt(2)) == {"status": "already_finished"}
    assert [r["status"] for r in rows()] == ["pending"] and scheduled.records() == ["started", "interrupted"]


@pytest.mark.parametrize("where", ["delete_leftovers", "_dispatch_memory_extraction"])
async def test_a_shutdown_after_the_end_changes_nothing(run, scheduled, monkeypatch, where):
    gate, attempt = slow(monkeypatch, workflow_executor, where), await scheduled.due()
    task = attempt()
    await reached(gate)
    task.cancel()
    await asyncio.sleep(0.02)
    gate.go.set()  # the thread is not given back before the files are deleted
    with pytest.raises(asyncio.CancelledError):
        await ended(task)
    assert await ended(attempt(2)) == {"status": "already_finished"}
    assert scheduled.records() == ["started", "completed"] and run.texts == ["go"]


async def test_one_that_never_gets_to_begin_still_ends(run, scheduled, monkeypatch):
    began, attempt = asyncio.Event(), await scheduled.due()

    async def prepare(*args, **kwargs):
        began.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(workflow_executor, "retrieve_soul_context", prepare)
    for number in range(1, worker.RUN_TRIES + 1):
        began.clear()
        task = attempt(number)
        async with asyncio.timeout(2):
            await began.wait()
        await shut_down(task)
    assert await ended(attempt(worker.RUN_TRIES + 1)) == {"status": "restarted"}
    assert run.texts == [] and scheduled.records() == ["error"] and len(scheduled.threads()) == 1


@pytest.mark.parametrize("where", ["before", "during"])
async def test_one_that_takes_too_long_ends_on_record(run, scheduled, monkeypatch, where):
    monkeypatch.setattr(worker, "_RUN_LIMIT", 0.1)
    if where == "before":
        slow(monkeypatch, workflow_executor, "retrieve_soul_context")
    else:
        run.before["agent"] = Gate()
    attempt = await scheduled.due()
    assert await ended(attempt()) == {"status": "error", "detail": worker.TOO_LONG_MESSAGE}
    assert scheduled.records() == (["error"] if where == "before" else ["started", "error"])
    assert run.texts == ([] if where == "before" else ["go"])


async def test_one_that_has_asked_did_not_take_too_long(run, scheduled, rows, monkeypatch):
    monkeypatch.setattr(worker, "_RUN_LIMIT", 0.1)
    run.plan, gate = [SEND], slow(monkeypatch, approval_manager, "create_approval")
    task = (await scheduled.due())()
    await reached(gate)
    await asyncio.sleep(0.2)
    gate.go.set()
    assert await ended(task) == {"status": "interrupted"}
    assert [r["status"] for r in rows()] == ["pending"] and scheduled.records() == ["started", "interrupted"]


async def test_one_that_fails_is_recorded_once(run, scheduled):
    async def fails():
        raise RuntimeError("purple elephant")

    run.before["agent"] = fails
    attempt = await scheduled.due()
    assert (await ended(attempt()))["status"] == "error"
    assert scheduled.records() == ["started", "error"]


def test_arq_gives_it_the_time_and_the_tries():
    [job] = [f for f in worker.WorkerSettings.functions if getattr(f, "name", "") == "run_scheduled_workflow"]
    assert worker._RUN_LIMIT < job.timeout_s and job.max_tries > worker.RUN_TRIES
