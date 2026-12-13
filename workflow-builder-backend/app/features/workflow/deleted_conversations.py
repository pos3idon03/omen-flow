"""What a run has stored goes with the conversation that it belongs to.

The state of a thread holds every message and result of it. Nothing can be read
there once the conversation is deleted, so it is only kept as long as something
depends on it: a run at work, or a question that a reviewer may still answer.
"""

from app.features.agents import waiting_steps
from app.features.auth import ownership
from app.features.workflow import pause_gate, stop, thread_lock, workflow_executor
from app.utils.errors import ThreadBusyError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def forget(thread_id: str) -> None:
    """Delete the stored state of a deleted conversation. A failure is only logged.

    A question that only its user could answer is ended first, as by a stop.
    """
    try:
        pauses = await pause_gate.open_pauses(thread_id)
        if pauses and not any(map(pause_gate.needs_reviewer, pauses)) and not await waiting_steps.step_of(thread_id):
            await stop.stop_thread(thread_id)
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
