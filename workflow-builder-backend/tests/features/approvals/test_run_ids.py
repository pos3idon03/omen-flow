"""Nobody can know a scheduled run's ids before it runs, and a late retry tells the end of its own run only."""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import schedule_dal
from app.features.approvals import approval_manager
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import run_event_stream, workflow_executor
from app.utils.errors import ApprovalOutOfDateError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_nobody_asked import down
from tests.features.approvals.test_plans_ask import PLAN, plan, three_steps  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND, scheduled  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import ended, job, reached, shut_down, slow
from tests.features.approvals.test_true_end import crash, now_due


@pytest.fixture
def ids(monkeypatch):
    """The run id and the thread id of every scheduled run that is started."""
    seen, real = [], workflow_executor.execute_workflow

    async def execute(*args, **kwargs):
        seen.append((kwargs["run_id"], kwargs["thread_id"]))
        return await real(*args, **kwargs)

    monkeypatch.setattr(workflow_executor, "execute_workflow", execute)
    return seen


def values(fake_redis) -> list[str]:
    return [value for key, value in fake_redis.redis.store.items() if key.startswith("scheduled_run:")]


# -- 1: the ids of a scheduled run ---------------------------------------------------------------------------------------

async def test_the_ids_do_not_follow_from_the_schedule(run, scheduled, ids, fake_redis):  # noqa: F811
    """The same due time of the same schedule, with nothing else known, gives other ids each time."""
    attempt = await scheduled.due()
    for _ in range(2):
        await ended(attempt())
        fake_redis.redis.store.clear()
    assert len(set(ids)) == 2 and len(scheduled.threads()) == 2


async def test_a_planted_message_does_not_reach_the_run(run, scheduled, fake_redis):  # noqa: F811
    attempt = await scheduled.due()
    digest = hashlib.sha256(fake_redis.jobs[-1].job_id.encode()).hexdigest()[:32]
    await workflow_executor.execute_workflow("wf-1", "PLANTED", thread_id=f"thread_{digest}")
    assert (await ended(attempt()))["thread_id"] != f"thread_{digest}"
    assert run.texts == ["PLANTED", "go"] and len(scheduled.threads()) == 2


async def test_every_try_has_the_same_ids(run, scheduled, ids, monkeypatch):  # noqa: F811
    with monkeypatch.context() as patch:
        gate, attempt = slow(patch, workflow_executor, "retrieve_soul_context"), await scheduled.due()
        task = attempt()
        await reached(gate)
        await shut_down(task)
    await ended(attempt(2))
    assert len(ids) == 2 and len(set(ids)) == 1 and scheduled.records() == ["started", "completed"]


async def test_two_jobs_never_share_ids(run, scheduled, ids, fake_db, fake_redis):  # noqa: F811
    for minutes in (3, 2, 1):
        now_due(fake_db, datetime.now(UTC) - timedelta(minutes=minutes))
        await scheduler_loop.run_cycle()
    for queued in fake_redis.jobs:
        await worker.run_scheduled_workflow({"job_id": queued.job_id, "job_try": 1}, *queued.args)
    assert len({run_id for run_id, _ in ids}) == len({thread for _, thread in ids}) == 3


async def test_the_value_is_kept_and_told_to_nobody(run, scheduled, ids, fake_db, fake_redis, caplog):  # noqa: F811
    caplog.set_level("DEBUG")
    attempt = await scheduled.due()
    result = await ended(attempt())
    [value] = values(fake_redis)
    assert uuid.UUID(value).version == 4
    [(run_id, thread_id)] = ids
    assert run_id not in thread_id  # who sees the thread does not know the run
    told = "".join((caplog.text, str(result), str(fake_db.rows("logger_activity")), run_id, thread_id))
    assert value not in told and uuid.UUID(value).hex not in told
    fake_redis.redis.pass_time(run_event_stream.BEGUN_TTL_SECONDS / 3600 - 1)
    await ended(attempt(2))
    assert values(fake_redis) == [value]
    fake_redis.redis.pass_time(2)
    assert await fake_redis.redis.get(f"scheduled_run:{fake_redis.jobs[-1].job_id}") is None


@pytest.mark.parametrize("broken", ["set", "get"])
async def test_without_redis_no_id_can_be_guessed_either(run, scheduled, fake_redis, monkeypatch, broken):  # noqa: F811
    attempt = await scheduled.due()
    monkeypatch.setattr(fake_redis.redis, broken, down)
    for _ in range(2):
        assert (await ended(attempt()))["status"] == "error"
    assert run.texts == [] and scheduled.records() == ["error", "error"] and len(scheduled.threads()) == 2


# -- 2: a stop after a crash ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("answered", [False, True])
async def test_a_stop_after_a_crash_closes_the_approval(run, rows, work, fake_db, fake_redis, answered):
    run.plan = [SEND]
    await job()
    crash(fake_db, fake_redis)
    [row] = rows()
    if answered:  # and its resume has not begun
        await approval_manager.resolve_approval(row["id"], "approved", None)
    await run_event_stream.request_cancellation("r1")
    assert await job(job_try=2) == {"status": "terminated"}
    [row] = rows()
    assert row["status"] == "superseded" and row["metadata"]["closed_by"] == "plan_stopped"
    with pytest.raises(ApprovalOutOfDateError):
        await approval_manager.resolve_approval(row["id"], "approved", None)
    await work()
    await scheduler_loop.repair_cycle()
    assert run.ran == [] and len(rows()) == 1


async def test_an_approval_that_cannot_be_closed_does_not_hide_the_stop(run, rows, fake_db, fake_redis, monkeypatch):
    run.plan = [SEND]
    await job()
    crash(fake_db, fake_redis)
    await run_event_stream.request_cancellation("r1")
    monkeypatch.setattr(approval_manager.approval_dal, "list_for_thread", down)
    assert await job(job_try=2) == {"status": "terminated"}
    assert fake_redis.events("r1")[-1]["type"] == "terminated"


async def test_a_retry_without_a_stop_keeps_the_approval(run, rows, fake_db, fake_redis):
    run.plan = [SEND]
    await job()
    crash(fake_db, fake_redis)
    assert await job(job_try=2) == {"status": "restarted"}
    assert [row["status"] for row in rows()] == ["pending"]


async def waits(plan, team) -> None:  # noqa: F811
    team.says("Looked.", asks(call("send_mail", "c1", to="a@example.com")))
    assert (await plan())["status"] == "waiting"


def lose_the_wait(fake_db, fake_redis) -> None:
    """The process of plan r1 died after its step had asked, before the plan said that it waits."""
    fake_db.rows("logger_activity").pop()
    fake_redis.redis.streams["run:r1"].pop()


async def test_a_plan_stopped_after_a_crash_ends_as_stopped(plan, team, rows, client, fake_db, fake_redis):  # noqa: F811
    await waits(plan, team)
    lose_the_wait(fake_db, fake_redis)
    await client.post("/deep-agent/runs/r1/terminate")
    args = ("r1", PLAN, "conv-1", "u")
    assert await worker.run_deep_agent_execute({"job_try": 2}, *args) == {"status": "terminated"}
    [row] = rows()
    assert row["status"] == "superseded" and row["metadata"]["closed_by"] == "plan_stopped"
    assert plan.types()[-1] == "terminated"
    assert fake_db.rows("logger_activity")[-1]["event_type"] == "workflow_terminated"


# -- 3: a cut off plan and a newer one -------------------------------------------------------------------------------------

@pytest.mark.parametrize("stopped", [False, True])
@pytest.mark.parametrize("stream", ["kept", "lost"])
async def test_a_cut_off_plan_ends_beside_a_newer_one(plan, team, rows, fake_db, fake_redis, stream, stopped):  # noqa: F811
    await waits(plan, team)
    lose_the_wait(fake_db, fake_redis)
    if stream == "lost":
        fake_redis.redis.streams.clear()
    team.says("Looked.", "Sent.", "Noted.")
    assert (await worker.run_deep_agent_execute({}, "r2", PLAN, "conv-1", "u"))["status"] == "completed"
    if stopped:
        await run_event_stream.request_cancellation("r1")
    told = {name: [dict(row) for row in fake_db.rows(name)] for name in (
        "logger_activity", "deep_agent_conversations", "deep_agent_messages",
    )}
    newer, before = fake_redis.events("r2"), len(plan.events())
    result = await worker.run_deep_agent_execute({"job_try": 2}, "r1", PLAN, "conv-1", "u")
    assert result == {"status": "terminated" if stopped else "restarted"}
    assert [e["type"] for e in plan.events()[before:]] == ["terminated" if stopped else "error"]
    assert [row["status"] for row in rows()] == ["superseded"]
    assert fake_redis.events("r2") == newer and {name: fake_db.rows(name) for name in told} == told
    again = await worker.run_deep_agent_execute({"job_try": 3}, "r1", PLAN, "conv-1", "u")
    assert again == {"status": "already_finished"} and len(plan.events()) == before + 1


async def test_a_newer_plan_that_waits_keeps_its_question(plan, team, rows, fake_db, fake_redis):  # noqa: F811
    await waits(plan, team)
    lose_the_wait(fake_db, fake_redis)
    three_steps(team)
    assert (await worker.run_deep_agent_execute({}, "r2", PLAN, "conv-1", "u"))["status"] == "waiting"
    await worker.run_deep_agent_execute({"job_try": 2}, "r1", PLAN, "conv-1", "u")
    by_run = {row["metadata"]["plan_run_id"]: row["status"] for row in rows()}
    assert by_run == {"r1": "superseded", "r2": "pending"} and plan.status() == "executing"


# -- 4 and 5: schedules that cannot be marked ------------------------------------------------------------------------------

@pytest.mark.parametrize("end", ["error", "interrupted"])
async def test_an_end_on_record_is_not_recorded_again(run, scheduled, rows, fake_db, fake_redis, monkeypatch, end):  # noqa: F811
    """Every hour, once arq has forgotten the result, the same due time is queued anew."""
    async def fails():
        raise RuntimeError("purple elephant")

    if end == "error":
        run.before["agent"] = fails
    else:
        run.plan = [SEND]
    at = datetime.now(UTC) - timedelta(minutes=1)
    monkeypatch.setattr(schedule_dal, "mark_executed", down)
    for _ in range(3):
        now_due(fake_db, at)
        await scheduler_loop.run_cycle()
        queued = fake_redis.jobs[-1]
        await worker.run_scheduled_workflow({"job_id": queued.job_id, "job_try": 1}, *queued.args)
        fake_redis.jobs.clear()
        fake_redis.redis.pass_time(2)
    assert scheduled.records() == ["started", end]
    assert [row["status"] for row in rows()] == ([] if end == "error" else ["pending"])


@pytest.mark.parametrize("broken", ["mark", "end date", "disable"])
async def test_one_schedule_does_not_hold_up_the_next(run, scheduled, fake_db, fake_redis, monkeypatch, caplog, broken):  # noqa: F811
    now_due(fake_db)
    first = fake_db.rows("workflow_schedules")[0]
    second = {**first, "id": "s-2", "workflow_id": "wf-2", "end_at": None}
    if broken == "end date":
        first["end_at"] = "someday"
    if broken == "disable":
        first["end_at"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()

    async def due():
        return [first, second]

    real = schedule_dal.mark_executed

    async def mark(schedule_id, next_run):
        if broken == "mark" and schedule_id == "s-1":
            raise RuntimeError("purple elephant")
        return await real(schedule_id, next_run)

    async def refuses(schedule_id):
        raise RuntimeError("purple elephant")

    monkeypatch.setattr(schedule_dal, "get_due_schedules", due)
    monkeypatch.setattr(schedule_dal, "mark_executed", mark)
    monkeypatch.setattr(schedule_dal, "disable_schedule", refuses)
    await scheduler_loop.run_cycle()
    assert [j.args[1] for j in fake_redis.jobs] == (["s-1", "s-2"] if broken == "mark" else ["s-2"])
    assert "schedule=s-1 error=" in caplog.text and "purple elephant" not in caplog.text


# -- 6: logs ---------------------------------------------------------------------------------------------------------------

def test_every_job_is_hidden_unless_it_carries_only_ids():
    names = {getattr(f, "name", None) or f.__name__ for f in worker.WorkerSettings.functions}
    shown = {name for name in names if f":{name}" not in worker._HideTriggerArguments._JOBS}
    assert shown == {"run_rag_extraction", "run_memory_consolidation", "run_tool_memory_consolidation"}
