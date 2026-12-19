"""arq answers None for a job that exists, and also when the connection broke as it was stored. Only the first is good news."""

from datetime import UTC, datetime, timedelta

import pytest

from app.features.evaluation import evaluation_manager
from app.features.queue import queue_manager
from app.features.queue.queue_manager import QueueReplyLostError
from app.features.scheduler.scheduler_loop import run_cycle

PLAN = {"reasoning": "", "steps": []}


async def _approved():
    return await queue_manager.enqueue_user_resume("r1", "w1", "t1", "yes", approval_id="a1", interrupt_id="i1", job_id="a1")


async def _typed_or_new():
    return await queue_manager.enqueue_user_workflow("a1", "w1", "hello", "t1")


async def _planning():
    return await queue_manager.enqueue_planning("run_deep_agent_plan", "a1", "c1")


async def _execute():
    return await queue_manager.enqueue_deep_agent_execute("a1", PLAN, "c1", "u1")


async def _step_done():
    return await queue_manager.enqueue_deep_agent_resume("r1", PLAN, "c1", "u1", "", 1, "", step_response="Paid.", job_id="a1")


async def _channel_message():
    return await queue_manager.enqueue_workflow_trigger("ch1", "telegram", "hi", {}, {}, job_id="a1")


EVERY = pytest.mark.parametrize("enqueue", [_approved, _typed_or_new, _planning, _execute, _step_done, _channel_message])


def breaks(fake_redis, monkeypatch) -> None:
    async def broken(*args, **kwargs) -> None: ...

    monkeypatch.setattr(fake_redis.arq_pool, "enqueue_job", broken)


@EVERY
async def test_nobody_is_told_that_it_is_queued(enqueue, fake_redis, monkeypatch):
    breaks(fake_redis, monkeypatch)
    with pytest.raises(QueueReplyLostError):
        await enqueue()


@EVERY
async def test_the_same_job_twice_is_fine(enqueue, fake_redis):
    await enqueue()
    await enqueue()
    assert len(fake_redis.arq_pool.jobs) == 1


@pytest.mark.parametrize("enqueue", [
    lambda: queue_manager.enqueue_workflow_trigger("ch1", "telegram", "hi", {}, {}), lambda: queue_manager.enqueue_rag_extraction("s1"),
])
async def test_without_an_id_of_its_own_it_is_noticed_too(enqueue, fake_redis, monkeypatch):
    breaks(fake_redis, monkeypatch)
    with pytest.raises(QueueReplyLostError):
        await enqueue()


async def test_a_schedule_stays_due_and_then_runs_once(fake_db, fake_redis, monkeypatch):
    due = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    fake_db.seed("workflow_schedules", {
        "id": "s1", "workflow_id": "w1", "interval_preset": "1d", "cron_expression": None, "prompt": "Go", "created_by": "u1",
        "enabled": True, "next_run_at": due, "end_at": None,
    })
    [row] = fake_db.rows("workflow_schedules")
    with monkeypatch.context() as patch:
        breaks(fake_redis, patch)
        await run_cycle()
    assert row["next_run_at"] == due and fake_redis.jobs == []
    await run_cycle()
    assert row["next_run_at"] > due and len(fake_redis.jobs) == 1

    row["next_run_at"] = due  # it was stored, but the answer was lost
    await run_cycle()
    assert len(fake_redis.jobs) == 1


async def test_an_evaluation_is_done_at_once(fake_db, fake_redis, monkeypatch):
    done = []

    async def inline(eval_id, *args, **kwargs):
        done.append(eval_id)

    monkeypatch.setattr(evaluation_manager, "run_evaluation_inline", inline)
    breaks(fake_redis, monkeypatch)
    await evaluation_manager.trigger_evaluation("t1", "w1")
    assert len(done) == 1
