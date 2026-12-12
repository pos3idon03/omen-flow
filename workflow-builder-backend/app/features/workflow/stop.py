"""Ending what a stopped run left waiting, so that no later answer runs the action it asked about.

Stop first sets a flag on the run (``request_cancellation``). Whoever can take
the thread then closes its approvals, ends its questions in the checkpoint and
records the stop (``_end``): the route that stops, or the run itself when it is
still at work. When neither can, the flag still refuses every answer, and the
next one to use the thread, or the scheduler, ends the questions.

Which run a thread's questions belong to is stored when a graph begins on it
(``thread_lock.Hold.own``), so stopping an old run never ends those of a newer one.

A plan is stopped with ``waiting_steps.stop_if_waiting``.
"""

import uuid
from datetime import UTC, datetime
from enum import Enum, auto
from functools import partial
from typing import Any

from app.dal import approval_dal, logger_activity_dal
from app.features.approvals import approval_manager, approval_resume
from app.features.observability import activity_manager
from app.features.workflow import pause_gate, thread_lock
from app.features.workflow.run_event_stream import (
    begun_thread,
    get_run_status,
    owner_of,
    own_thread,
    publish_event,
    request_cancellation,
    was_stopped,
    was_thread_stopped,
)
from app.utils.errors import RunLockUnavailableError, ThreadBusyError
from app.utils.logger import get_logger

logger = get_logger(__name__)

_FINAL = ["workflow_completed", "workflow_terminated"]
_LIFECYCLE = ["workflow_started", "workflow_resumed", "workflow_interrupted", "workflow_error", *_FINAL]


class Outcome(Enum):
    ENDED = auto()
    NOT_YET = auto()  # the run still at work on the thread does it, or else the next one to use the thread
    NOT_ITS_THREAD = auto()  # another run has the thread since
    NOT_BEGUN = auto()  # it has no thread yet, and will not begin


async def stop_run(run_id: str) -> Outcome:
    """Stop this run, and end what it waits for. Raises when the flag cannot be set."""
    await request_cancellation(run_id)
    try:
        thread_id = await begun_thread(run_id)
        if not (thread_id and await owner_of(thread_id) == run_id):
            answer = await _unused_answer(run_id)
            if answer is None:
                return Outcome.NOT_ITS_THREAD if thread_id else Outcome.NOT_BEGUN
            thread_id = answer["thread_id"]
        return await _hold_and_end(thread_id, run_id)
    except Exception as exc:
        logger.error("Stopped run not ended yet: run=%s error=%s", run_id, type(exc).__name__)
        return Outcome.NOT_YET


async def _unused_answer(run_id: str) -> dict[str, Any] | None:
    """The approval whose answer this run was to pass on, while it has not."""
    try:
        approval = await approval_dal.get_approval(str(uuid.UUID(run_id)))
    except ValueError:
        return None  # not the run of an approval
    if approval and approval["status"] != "pending" and approval_resume.is_open(approval):
        return approval
    return None


async def _hold_and_end(thread_id: str, run_id: str) -> Outcome:
    async def end() -> Outcome:
        # Read again: until the thread was taken, another run may have used it.
        if await owner_of(thread_id) != run_id:
            answer = await _unused_answer(run_id)
            if not answer or not await pause_gate.find_waiting_pause(thread_id, answer["interrupt_data"]):
                return Outcome.NOT_ITS_THREAD
        await _end(thread_id, run_id)
        return Outcome.ENDED

    try:
        async with thread_lock.hold(thread_id) as held:
            return await held.finish(end)
    except (ThreadBusyError, RunLockUnavailableError):
        logger.info("Stopped run not ended yet, its thread is not free: thread=%s", thread_id)
        return Outcome.NOT_YET


async def flag_thread(thread_id: str) -> str | None:
    """Let the last run of this thread know that it is stopped. None when no run is known."""
    owner = await owner_of(thread_id)
    if owner is None and await pause_gate.waits(thread_id):  # from before owners were stored, or long ago
        owner = uuid.uuid4().hex
        await own_thread(thread_id, owner)
    if owner:
        await request_cancellation(owner)
    return owner


async def stop_thread(thread_id: str) -> Outcome:
    """``stop_run`` for the last run of this thread, whichever that is."""
    owner = await flag_thread(thread_id)
    return await _hold_and_end(thread_id, owner) if owner else Outcome.NOT_BEGUN


async def end_if_stopped(thread_id: str, answer_run_id: str | None = None) -> bool:
    """End what a stopped run left on this thread. Only for the holder of the thread. Returns whether it was stopped.

    ``answer_run_id`` is the run that was to pass an answer on, which may have been stopped instead.
    """
    if not await was_thread_stopped(thread_id) and not (answer_run_id and await was_stopped(answer_run_id)):
        return False
    if await pause_gate.waits(thread_id):
        await _end(thread_id, await owner_of(thread_id))
    return True


async def finish_stop(thread_id: str) -> None:
    """``end_if_stopped`` for a thread that nobody holds. When somebody does, they do it."""
    try:
        async with thread_lock.hold(thread_id) as held:
            await held.finish(lambda: end_if_stopped(thread_id))
    except (ThreadBusyError, RunLockUnavailableError):
        logger.info("Stopped run not ended yet, its thread is not free: thread=%s", thread_id)


async def _end(thread_id: str, run_id: str | None) -> None:
    """Either of the first two is enough to refuse an answer. A failure is only logged: the flag stays."""
    for end in (
        partial(approval_manager.close_for_thread, thread_id, "plan_stopped"),
        partial(_end_questions, thread_id),
        partial(_record_and_tell, thread_id, run_id),
    ):
        try:
            await end()
        except Exception as exc:
            logger.error("Stopped run not fully ended: thread=%s error=%s", thread_id, type(exc).__name__)


async def _end_questions(thread_id: str) -> None:
    if await pause_gate.waits(thread_id):
        await pause_gate.end_questions(thread_id)


async def _record_and_tell(thread_id: str, run_id: str | None) -> None:
    if await record_stop(thread_id) == "workflow_completed":
        return  # it ended just before
    last = await get_run_status(run_id) if run_id else None
    if last and last["status"] not in ("done", "error", "terminated"):  # not every run has a stream
        await publish_event(run_id, {"type": "terminated", "thread_id": thread_id})


async def record_stop(thread_id: str, **fields: Any) -> str | None:
    """Record the stop in the activity log, once. Returns what the last record was before.

    Nothing is recorded for a run that is over. ``fields`` is what the caller
    knows about the run; otherwise its last record says it.
    """
    records = await logger_activity_dal.list_activities(thread_id=thread_id, event_types=_LIFECYCLE, limit=1)
    last = records[0] if records else {}
    if last.get("event_type") not in _FINAL:
        await activity_manager.log_event(**{
            "workflow_id": last.get("workflow_id"), "workflow_name": last.get("workflow_name") or "",
            "thread_id": thread_id, "source": "workflow" if last else "agent_testing",
            "event_type": "workflow_terminated", "finished_at": datetime.now(UTC), **fields,
        })
    return last.get("event_type")
