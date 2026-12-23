"""What a run has stored goes with the conversation that it belongs to.

The state of a thread holds every message and result of it. Nothing can be read
there once the conversation is deleted, so its run is stopped, also a queued one, and
the state is deleted as soon as that run has let go of the thread (``finish``). It is only
kept as long as something depends on it: a question that a reviewer may still answer.
From the moment of the deletion no run writes to the history of the chat.
"""

from app.dal import agent_chat_dal
from app.features.agents import waiting_steps
from app.features.auth import ownership
from app.features.workflow import pause_gate, stop, thread_lock, video_jobs, workflow_executor
from app.features.workflow.run_event_stream import is_deleted, mark_deleted, queued_for, request_cancellation
from app.utils.errors import ThreadBusyError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def _is_for_nobody(thread_id: str) -> bool:
    """Whether a run is queued or at work here, or asks what only the user of the chat could answer. Not the step of a plan."""
    if await waiting_steps.step_of(thread_id):
        return False
    if await thread_lock.holder_of(thread_id) or await queued_for(thread_id):
        return True
    pauses = await pause_gate.open_pauses(thread_id)
    return bool(pauses) and not any(map(pause_gate.needs_reviewer, pauses))


async def forget(thread_id: str) -> None:
    """End what is at work for a deleted conversation, and delete what it has stored. A failure is only logged."""
    try:
        await mark_deleted(thread_id)
        if await _is_for_nobody(thread_id):
            await stop.stop_thread(thread_id)
    except Exception as exc:
        logger.error("Run of a deleted conversation not stopped: thread=%s error=%s", thread_id, type(exc).__name__)
    await _delete(thread_id)


async def stop_if_deleted(run_id: str, thread_id: str | None) -> None:
    """Just before a job works: the run of a deleted conversation counts as stopped. ``forget`` may have come before it was queued.

    Not for the answer of a reviewer, which still counts.
    """
    if thread_id and await is_deleted(thread_id):
        await request_cancellation(run_id)


async def finish(thread_id: str | None) -> None:
    """After a run: delete what it has stored when its conversation was deleted meanwhile. A failure is only logged."""
    try:
        if not thread_id or not await is_deleted(thread_id):
            return
    except Exception as exc:
        logger.error("Deletion of a conversation not checked: thread=%s error=%s", thread_id, type(exc).__name__)
        return
    await _delete(thread_id)


async def _delete(thread_id: str) -> None:
    try:
        await agent_chat_dal.delete_on_thread(thread_id)
        await video_jobs.forget(thread_id)
        async with thread_lock.hold(thread_id):
            if await pause_gate.waits(thread_id):
                logger.info("State of a deleted conversation kept, it waits: thread=%s", thread_id)
                return
            await workflow_executor.delete_leftovers(thread_id)
            await pause_gate.delete_state(thread_id)
    except ThreadBusyError:
        logger.info("State of a deleted conversation kept, a run is at work: thread=%s", thread_id)
    except Exception as exc:
        logger.error("State of a deleted conversation not deleted: thread=%s error=%s", thread_id, type(exc).__name__)


async def forget_own(thread_id: str | None, user_id: str) -> None:
    """``forget`` for a thread that the conversation only names, unless it is somebody else's."""
    if thread_id and await ownership.owner_of(thread_id) == user_id:
        await forget(thread_id)
