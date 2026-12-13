"""Runs that were cut off from outside: what the activity log and the app's stream still have to say about them."""

from datetime import UTC, datetime

from app.dal import logger_activity_dal, workflow_dal
from app.features.observability import activity_manager
from app.features.workflow import pause_gate
from app.utils.logger import get_logger

logger = get_logger(__name__)

_STARTS = {"workflow_started", "workflow_resumed"}
_ENDS = {"workflow_completed", "workflow_terminated"}
_OPEN_ENDS = {"workflow_error", "workflow_interrupted"}


class RecordsUnreadableError(Exception):
    """The activity log cannot say what happened on a thread. Nothing was changed: try again."""


async def _recorded_since(thread_id: str, since: datetime) -> set[str]:
    """What the thread has on record since the run that began then: other runs, and ends, also its own.

    Compared by ``started_at``, which the app writes: the records of one run share it.
    ``RecordsUnreadableError`` when they cannot be read, which says nothing about what happened.
    """
    try:
        events = await logger_activity_dal.list_activities(
            thread_id=thread_id, event_types=[*_STARTS, *_ENDS, *_OPEN_ENDS], limit=50,
        )
    except Exception as exc:
        logger.error("Records of a thread not read: thread=%s error=%s", thread_id, type(exc).__name__)
        raise RecordsUnreadableError() from exc
    found = set()
    for event in events:
        at = datetime.fromisoformat(event.get("started_at") or event["created_at"])
        if at > since or (at == since and event["event_type"] not in _STARTS):
            found.add(event["event_type"])
    return found


async def went_on(thread_id: str, since: datetime) -> bool:
    """Whether the thread has another run, or is completed or stopped, since the run that began then."""
    return not (_STARTS | _ENDS).isdisjoint(await _recorded_since(thread_id, since))


async def end_of_cut_off_run(thread_id: str, since: datetime | None, stopped: bool = False) -> str | None:
    """What to record now for a run that was cut off, maybe hours ago, and that the user may have ``stopped``.

    None: nothing, because its thread went on or the run has an end on record.
    """
    recorded = await _recorded_since(thread_id, since) if since else set()
    if recorded & (_STARTS | _ENDS):
        return None
    if stopped:
        return "workflow_terminated"
    if recorded:
        return None
    try:
        if await pause_gate.reviewer_question(thread_id):
            return "workflow_interrupted"
    except Exception as exc:
        logger.error("Thread of a cut off run not checked: thread=%s error=%s", thread_id, type(exc).__name__)
    return "workflow_error"


async def record_interrupted_resume(
    run_id: str, workflow_id: str, thread_id: str, message: str, target_type: str = "workflow",
    event_type: str | None = "workflow_error", stopped: bool = False,
) -> None:
    """Record a run or resume that was cut off, as a failed one is recorded.

    ``event_type`` is what the activity log gets; with None only the run's stream is told.
    With ``stopped`` the stream says that the user stopped it, not ``message``.
    """
    from app.features.workflow.run_event_stream import publish_event

    is_agent = target_type == "agent"
    workflow_name = ""
    if event_type and not is_agent:
        try:
            workflow_name = (await workflow_dal.get_workflow(workflow_id) or {}).get("name", "")
        except Exception as exc:
            logger.warning("Workflow name not read: workflow=%s error=%s", workflow_id, type(exc).__name__)
    if event_type:
        await activity_manager.log_event(
            workflow_id=None if is_agent else workflow_id,
            workflow_name=workflow_name,
            thread_id=thread_id,
            source="agent_testing" if is_agent else "workflow",
            event_type=event_type,
            finished_at=datetime.now(UTC),
        )
    if stopped:
        await publish_event(run_id, {"type": "terminated", "thread_id": thread_id})
    else:
        await publish_event(run_id, {"type": "error", "message": message})
