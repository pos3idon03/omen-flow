"""Finding the runs that wait for a reviewer whom nobody asked.

Storing the approval can fail, or the process can end just before it. Who uses
the conversation next repairs that (``pause_gate.ensure_typed_allowed``), but a
scheduled run has nobody who does. So the scheduler looks too.

No record says that an approval is missing. Where one could be is known from two
records that the app keeps anyway: every workflow run and resume logs its start
before its graph begins, and an approval that was answered may have been given
up. Each pass reads a few of both and goes on where the last one ended, so the
work per pass does not grow with the number of runs.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

import psycopg

from app.dal import approval_dal, logger_activity_dal
from app.features.workflow import checkpoint_pool, pause_gate, thread_lock
from app.features.workflow.run_event_stream import was_thread_stopped
from app.utils.errors import ThreadBusyError
from app.utils.logger import get_logger

logger = get_logger(__name__)

BATCH = 20  # records of each kind per pass
PASS_SECONDS = 20
LOOK_BACK = timedelta(days=3)  # an answer is given up after one day
SETTLED_AFTER = timedelta(minutes=1)  # a start is logged a moment before its run takes the thread

Read = Callable[[str, int], Awaitable[list[dict[str, Any]]]]  # records after a time, oldest first

_STARTS = ["workflow_started", "workflow_resumed", "trigger_started"]
_CHECKPOINTS_DOWN = (OSError, psycopg.OperationalError)  # includes TimeoutError


class _Walk:
    """Goes through the records of one kind, from the oldest to the newest, again and again.

    A thread that waits for no reviewer is not looked at again until it has a
    newer record: only another run could make it wait.
    """

    def __init__(self, read: Read, time_column: str) -> None:
        self._read, self._time_column = read, time_column
        self._after = ""
        self._settled: dict[str, str] = {}  # thread id -> time of its last record then

    async def next_threads(self) -> dict[str, str]:
        """Thread ids, with the time of their last record."""
        oldest = (datetime.now(timezone.utc) - LOOK_BACK).isoformat()
        records = await self._read(max(self._after, oldest), BATCH)
        self._after = records[-1][self._time_column] if len(records) == BATCH else ""
        self._settled = {thread: time for thread, time in self._settled.items() if time >= oldest}
        threads = {r["thread_id"]: r[self._time_column] for r in records if r.get("thread_id")}
        return {thread: time for thread, time in threads.items() if self._settled.get(thread, "") < time}

    def settle(self, thread_id: str, time: str) -> None:
        if time < (datetime.now(timezone.utc) - SETTLED_AFTER).isoformat():
            self._settled[thread_id] = time


async def _read_starts(after: str, limit: int) -> list[dict[str, Any]]:
    return await logger_activity_dal.list_activities(
        start_date=after, event_types=_STARTS, limit=limit, ascending=True,
    )


async def _read_answers(after: str, limit: int) -> list[dict[str, Any]]:
    return await approval_dal.list_resolved(after, limit)


def new_walks() -> list[_Walk]:
    return [_Walk(_read_starts, "created_at"), _Walk(_read_answers, "resolved_at")]


_WALKS = new_walks()


async def _is_stopped(thread_id: str) -> bool:
    """Whether the thread was stopped and has not run since. A late error record changes nothing about that."""
    last = await logger_activity_dal.list_activities(
        thread_id=thread_id, event_types=[*_STARTS, "workflow_terminated"], limit=1,
    )
    return bool(last) and last[0]["event_type"] == "workflow_terminated"


async def _look_at(walk: _Walk, thread_id: str, time: str) -> None:
    """Looking changes nothing; the repair takes the thread first and checks again."""
    from app.features.workflow import reviewer_questions

    try:
        await thread_lock.ensure_free(thread_id)
    except ThreadBusyError:
        return
    paused = await pause_gate.reviewer_question(thread_id)
    if paused is None:
        walk.settle(thread_id, time)
    elif await was_thread_stopped(thread_id) or (
        await reviewer_questions.is_nobody_asked(thread_id, paused) and not await _is_stopped(thread_id)
    ):
        await reviewer_questions.repair_question(thread_id)


async def _pass() -> None:
    for walk in _WALKS:
        try:
            threads = await walk.next_threads()
        except Exception as exc:
            logger.error("Unasked questions not looked for: error=%s", type(exc).__name__)
            continue
        for thread_id, time in threads.items():
            try:
                await _look_at(walk, thread_id, time)
            except _CHECKPOINTS_DOWN:
                raise
            except Exception as exc:
                logger.error("Question not checked: thread=%s error=%s", thread_id, type(exc).__name__)


async def ask_where_nobody_was() -> None:
    """One pass. It ends early when the checkpoints cannot be read, or after ``PASS_SECONDS``.

    What it did not come to is looked at in the next round.
    """
    # Not under the time limit: cut off while it connects, it would leave its connections open.
    if await checkpoint_pool.get_async_postgres_saver() is None:
        return
    try:
        async with asyncio.timeout(PASS_SECONDS):
            await _pass()
    except _CHECKPOINTS_DOWN as exc:
        logger.error("Search for unasked questions ended early: error=%s", type(exc).__name__)
