"""Deletes the app's own record of a plan that finished, after 30 days without activity.

What is known about the run of a plan is kept in the checkpoint store
(``pause_gate.set_plan_run``). The records of a plan that waits or was stopped are a
safety feature: they refuse a late answer. So a record goes only when it is the only
one of its run and says that no step is open, and nothing else knows of something
unfinished. Without it the run reads the same: no step is open.

The run of a plan that asked the user, or went on with their answer, stays too,
like the pause (``plan-pause-*``) that names it. Nobody can tell from outside whether
such a run still waits, and no lock keeps an answer out meanwhile
(``waiting_steps.take_pause``): an answer whose pause is gone would not be refused.
"""

from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

from app.dal import approval_dal
from app.features.approvals import approval_resume
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import pause_gate, thread_lock
from app.features.workflow.checkpoint_pool import get_async_postgres_saver
from app.features.workflow.run_event_stream import get_run_status, is_cancellation_requested
from app.utils.errors import ThreadBusyError
from app.utils.logger import get_logger

logger = get_logger(__name__)

KEEP = timedelta(days=30)
BATCH = 200  # runs looked at in one round
_LOOKED_KEY = "finished_plans:looked"  # while it exists, nobody looks
_LOOK_EVERY_SECONDS = 3600
_AFTER_KEY = "finished_plans:after"  # the last run looked at, so that those that stay do not block the others

_FINISHED = {"open_step": None}  # all that ``pause_gate.plan_run`` knows about such a run

# The runs with this one record and no other, by the time of its last write. The id of a run has no hyphen.
_OLD_RUNS = """
SELECT run_id, last FROM (
    SELECT split_part(thread_id, '-', 3) AS run_id, min(thread_id) AS first_record, max(thread_id) AS last_record,
           max((checkpoint->>'ts')::timestamptz) AS last
    FROM checkpoints WHERE starts_with(thread_id, 'plan-run-') GROUP BY 1
) AS runs
WHERE first_record = last_record AND first_record = 'plan-run-' || run_id || '-open_step'
  AND last < %s AND (last, run_id) > (%s, %s)
  AND run_id NOT IN (
    SELECT coalesce(checkpoint->'channel_values'->>'run_id', '')
    FROM checkpoints WHERE starts_with(thread_id, 'plan-pause-')
  )
ORDER BY last, run_id LIMIT %s
"""

_Place = tuple[datetime, str]  # in the order of that query
_START: _Place = (datetime.min.replace(tzinfo=UTC), "")


def _now() -> datetime:
    return datetime.now(UTC)


async def _old_runs(saver: Any, before: datetime, after: _Place, limit: int) -> list[tuple[str, datetime]]:
    async with saver.conn.connection() as conn:
        return await (await conn.execute(_OLD_RUNS, (before, *after, limit))).fetchall()


async def _last_place() -> _Place:
    last, _, run_id = (await redis_manager.redis.get(_AFTER_KEY) or "").partition("|")
    return (datetime.fromisoformat(last), run_id) if last else _START


async def remove_old_records() -> None:
    """Look at the next ``BATCH`` runs, oldest first. Once an hour, in one process. An error ends the round."""
    if not await redis_manager.redis.set(_LOOKED_KEY, "1", nx=True, ex=_LOOK_EVERY_SECONDS):
        return
    saver = await get_async_postgres_saver()
    if saver is None:
        return
    before = _now() - KEEP
    runs = await _old_runs(saver, before, await _last_place(), BATCH)
    removed = 0
    try:
        for run_id, last in runs:
            # Before the look: one that cannot be read does not end every round.
            await redis_manager.redis.set(_AFTER_KEY, f"{last.isoformat()}|{run_id}")
            removed += await _remove(saver, run_id, before)
        if len(runs) < BATCH:
            await redis_manager.redis.delete(_AFTER_KEY)
    finally:
        if removed:
            logger.info("Records of finished plans removed: count=%d", removed)


async def _remove(saver: Any, run_id: str, before: datetime) -> bool:
    """Whether the record was deleted. The threads of its agents are held meanwhile, as an answer and a stop do."""
    threads = {row["thread_id"] for row in await approval_dal.list_for_plan(run_id)}
    try:
        async with AsyncExitStack() as holds:
            for thread_id in sorted(threads):
                await holds.enter_async_context(thread_lock.hold(thread_id))
            if not await _is_over(saver, run_id, before):
                return False
            await saver.adelete_thread(_record(run_id))
            return True
    except ThreadBusyError:
        return False


def _record(run_id: str) -> str:
    return f"{pause_gate.plan_run_thread(run_id)}-open_step"


async def _is_over(saver: Any, run_id: str, before: datetime) -> bool:
    """Whether nothing of this run is open, for certain. Raises when that cannot be read."""
    if await is_cancellation_requested(run_id) or await get_run_status(run_id):
        return False
    for row in await approval_dal.list_for_plan(run_id):
        if approval_resume.is_open(row) or (row.get("metadata") or {}).get("closed_by") == "plan_stopped":
            return False
        if await pause_gate.waits(row["thread_id"]):  # also with an approved action that did not end
            return False
    if await pause_gate.plan_run(run_id) != _FINISHED:
        return False
    saved = await saver.aget_tuple({"configurable": {"thread_id": _record(run_id), "checkpoint_ns": ""}})
    return bool(saved) and datetime.fromisoformat(saved.checkpoint["ts"]) < before
