"""Passing an answered approval on to its workflow, exactly once.

The answer is stored first and queued second. Two times in the approval's
metadata say how far it got: ``resume_queued_at`` and ``resume_started_at``
(just before the graph runs). An answer with neither was lost on the way, and
``requeue_lost_resumes`` queues it again.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

from app.dal import approval_dal
from app.features.queue import queue_manager
from app.utils.errors import BackpressureError
from app.utils.logger import get_logger

logger = get_logger(__name__)

REQUEUE_AFTER = timedelta(minutes=1)
REQUEUE_UNTIL = timedelta(days=1)
REQUEUE_BATCH = 50


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _human_input(approval: dict[str, Any]) -> str:
    if approval["status"] == "approved":
        return "approved"
    feedback = approval.get("feedback")
    return f"rejected: {feedback}" if feedback else "rejected"


def run_id_of(approval: dict[str, Any]) -> str:
    """The run id under which the app can follow the resume."""
    return str(approval["id"]).replace("-", "")


async def queue_resume(approval: dict[str, Any]) -> None:
    """Queue the stored decision.

    The run id and the job id come from the approval, so queueing again finds
    the same job. Raises as ``enqueue_user_resume`` does.
    """
    requested_by = approval.get("requested_by")
    await queue_manager.enqueue_user_resume(
        run_id=run_id_of(approval),
        workflow_id=approval["workflow_id"],
        thread_id=approval["thread_id"],
        human_input=_human_input(approval),
        user_id=str(requested_by) if requested_by else None,
        job_id=f"approval_resume:{approval['id']}",
        approval_id=str(approval["id"]),
        interrupt_id=approval["interrupt_data"]["interrupt_id"],
    )
    await mark_queued(approval)
    logger.info(
        "Workflow resume enqueued after approval: approval=%s decision=%s",
        approval["id"], approval["status"],
    )


async def requeue_lost_resumes() -> int:
    """Queue answers that were stored but never confirmed as queued. Returns how many.

    Safe to repeat: the job id is the same, and the job answers only the pause
    the approval was made for. Approvals without a pause id are from before
    this was recorded and are left alone.
    """
    now = datetime.now(timezone.utc)
    lost = await approval_dal.list_resumes_never_queued(
        (now - REQUEUE_UNTIL).isoformat(), (now - REQUEUE_AFTER).isoformat(), REQUEUE_BATCH,
    )
    queued = 0
    for approval in lost:
        try:
            await queue_resume(approval)
        except BackpressureError:
            logger.warning("Lost approval resumes wait, the queue is full")
            break
        except Exception as exc:
            logger.error(
                "Lost approval resume not queued: approval=%s error=%s",
                approval["id"], type(exc).__name__,
            )
            continue
        queued += 1
    return queued


# ---------------------------------------------------------------------------
# How far the resume got
# ---------------------------------------------------------------------------


async def mark_queued(approval: dict[str, Any]) -> None:
    """A failure is only logged: without the mark the answer is queued again, harmlessly."""
    try:
        await approval_dal.mark_queued(
            approval["id"], {**(approval.get("metadata") or {}), "resume_queued_at": _now()},
        )
    except Exception as exc:
        logger.warning(
            "Approval not marked as queued: approval=%s error=%s", approval["id"], type(exc).__name__,
        )


async def _change_metadata(approval_id: str, key: str, value: str | None) -> None:
    """Set or remove one key. Only the approval's own job calls this."""
    try:
        approval = await approval_dal.get_approval(approval_id)
        if not approval:
            return
        metadata = {k: v for k, v in (approval.get("metadata") or {}).items() if k != key}
        if value:
            metadata[key] = value
        await approval_dal.set_metadata(approval_id, metadata)
    except Exception as exc:
        logger.warning(
            "Approval progress not stored: approval=%s key=%s error=%s",
            approval_id, key, type(exc).__name__,
        )


async def mark_started(approval_id: str) -> None:
    await _change_metadata(approval_id, "resume_started_at", _now())


async def unmark_started(approval_id: str) -> None:
    """The graph refused the answer, so nothing started after all."""
    await _change_metadata(approval_id, "resume_started_at", None)


async def never_started(approval_id: str) -> bool:
    """True only when the approval is readable and says that nothing ran for it."""
    try:
        approval = await approval_dal.get_approval(approval_id)
    except Exception as exc:
        logger.warning("Approval not read: approval=%s error=%s", approval_id, type(exc).__name__)
        return False
    return bool(approval) and "resume_started_at" not in (approval.get("metadata") or {})


async def mark_out_of_date(approval_id: str) -> dict[str, Any] | None:
    """Close an answered approval whose pause ended before the answer arrived.

    Returns None, and changes nothing, when the answer did reach the workflow
    earlier and this is only a repeat.
    """
    approval = await approval_dal.get_approval(approval_id)
    if not approval or "resume_started_at" in (approval.get("metadata") or {}):
        return None
    await approval_dal.change_status(approval_id, approval["status"], "superseded")
    return approval
