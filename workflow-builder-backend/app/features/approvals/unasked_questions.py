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

from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from app.dal import approval_dal, logger_activity_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)

BATCH = 20  # records of each kind per pass
LOOK_BACK = timedelta(days=3)  # an answer is given up after one day

Read = Callable[[str, int], Awaitable[list[dict[str, Any]]]]  # records after a time, oldest first

_STARTS = ["workflow_started", "workflow_resumed", "trigger_started"]
_STATES = ["workflow_started", "workflow_resumed", "workflow_interrupted", "workflow_error", "workflow_terminated"]


class _Walk:
    """Goes through the records of one kind, from the oldest to the newest, again and again."""

    def __init__(self, read: Read, time_column: str) -> None:
        self._read, self._time_column = read, time_column
        self._after = ""

    async def next_threads(self) -> list[str]:
        oldest = (datetime.now(timezone.utc) - LOOK_BACK).isoformat()
        records = await self._read(max(self._after, oldest), BATCH)
        self._after = records[-1][self._time_column] if len(records) == BATCH else ""
        return list(dict.fromkeys(r["thread_id"] for r in records if r.get("thread_id")))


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
    """Whether the last thing that happened on the thread is that its run was stopped."""
    last = await logger_activity_dal.list_activities(thread_id=thread_id, event_types=_STATES, limit=1)
    return bool(last) and last[0]["event_type"] == "workflow_terminated"


async def ask_where_nobody_was() -> None:
    """One pass. Looking changes nothing; the repair takes the thread first and checks again."""
    from app.features.workflow import workflow_executor

    for walk in _WALKS:
        try:
            threads = await walk.next_threads()
        except Exception as exc:
            logger.error("Unasked questions not looked for: error=%s", type(exc).__name__)
            continue
        for thread_id in threads:
            try:
                if await workflow_executor.is_nobody_asked(thread_id) and not await _is_stopped(thread_id):
                    await workflow_executor.repair_question(thread_id)
            except Exception as exc:
                logger.error("Question not checked: thread=%s error=%s", thread_id, type(exc).__name__)
