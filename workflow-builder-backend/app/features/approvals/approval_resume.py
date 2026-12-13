"""Passing an answered approval on to its workflow or standalone agent, exactly once.

The answer is stored first and queued second. Two times in the approval's
metadata say how far it got: ``resume_queued_at`` and ``resume_started_at``
(just before the graph runs). An answer that did not start, and has no job that
could still start it, was lost on the way: ``requeue_lost_resumes`` queues it
again.
"""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from app.dal import approval_dal
from app.features.queue import queue_manager
from app.features.workflow import thread_lock
from app.features.workflow.run_event_stream import is_cancellation_requested
from app.utils.errors import (
    OUT_OF_DATE_MESSAGE,
    ApprovalOutOfDateError,
    BackpressureError,
    QuestionStoppedError,
    RunStoppedError,
    WorkflowCompilationError,
    WorkflowNotFoundError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

REQUEUE_AFTER = timedelta(minutes=1)
REQUEUE_UNTIL = timedelta(days=1)
REQUEUE_BATCH = 50


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def target_of(approval: dict[str, Any]) -> str:
    """What waits for the answer: ``"agent"``, or ``"workflow"``, also for rows that do not say.

    Its id is in ``workflow_id`` in both cases.
    """
    return (approval.get("metadata") or {}).get("target_type") or "workflow"


def is_gone(exc: Exception) -> bool:
    """Whether ``exc``, from loading an approval's workflow, means that it was read and is not there.

    Then nobody should be asked again. A failed or unreadable read says nothing
    about that, so the question stays.
    """
    return isinstance(exc, (WorkflowNotFoundError, WorkflowCompilationError))


def _human_input(approval: dict[str, Any]) -> str:
    if approval["status"] == "approved":
        return "approved"
    feedback = approval.get("feedback")
    return f"rejected: {feedback}" if feedback else "rejected"


def _job_id(approval: dict[str, Any]) -> str:
    return f"approval_resume:{approval['id']}"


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
        job_id=_job_id(approval),
        approval_id=str(approval["id"]),
        interrupt_id=approval["interrupt_data"]["interrupt_id"],
        target_type=target_of(approval),
    )
    await mark_queued(approval)
    logger.info(
        "Resume enqueued after approval: approval=%s decision=%s",
        approval["id"], approval["status"],
    )


async def _with_lost_jobs(after: str, before: str) -> list[dict[str, Any]]:
    """Answers that were queued and did not start, whose job certainly no longer exists.

    All of them are looked at, because answers that wait for their turn may come first.
    """
    lost: list[dict[str, Any]] = []
    offset = 0
    while len(lost) < REQUEUE_BATCH:
        page = await approval_dal.list_resumes_never_started(after, before, REQUEUE_BATCH, offset)
        for approval in page:
            if await queue_manager.is_job_gone(_job_id(approval)):
                logger.warning(
                    "Approval answer was queued but its job is lost, queueing it again: approval=%s",
                    approval["id"],
                )
                lost.append(approval)
        if len(page) < REQUEUE_BATCH:
            break
        offset += REQUEUE_BATCH
    return lost


async def _report_given_up(before: str) -> None:
    """Log, once, each answer that never reached its workflow and is too old to be repeated."""
    for approval in await approval_dal.list_resumes_given_up(before, REQUEUE_BATCH):
        logger.error(
            "Approval answer never reached its workflow and is now too old: approval=%s workflow=%s thread=%s",
            approval["id"], approval.get("workflow_id"), approval.get("thread_id"),
        )
        await give_up(approval)


async def _is_stopped(approval: dict[str, Any]) -> bool:
    """Whether the user stopped the run that this answer goes to, or the plan that waits for it."""
    plan_run_id = (approval.get("metadata") or {}).get("plan_run_id")
    return await is_cancellation_requested(run_id_of(approval)) or bool(
        plan_run_id and await is_cancellation_requested(plan_run_id)
    )


async def requeue_lost_resumes() -> int:
    """Queue answers again that were stored but did not reach the worker. Returns how many.

    An answer whose run was stopped is given up instead.

    Safe to repeat: the job id is the same, and the job answers only the pause
    the approval was made for. Approvals without a pause id are from before
    this was recorded and are left alone.
    """
    now = datetime.now(timezone.utc)
    after, before = (now - REQUEUE_UNTIL).isoformat(), (now - REQUEUE_AFTER).isoformat()
    lost = await approval_dal.list_resumes_never_queued(after, before, REQUEUE_BATCH)
    for step in (_report_given_up(after), _with_lost_jobs(after, before)):
        try:
            lost += await step or []
        except Exception as exc:  # the others are still repaired
            logger.error("Lost approval answers not checked: error=%s", type(exc).__name__)
    queued = 0
    for approval in lost:
        try:
            if await _is_stopped(approval):
                await give_up(approval)
                continue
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


def is_open(approval: dict[str, Any]) -> bool:
    """Whether a reviewer can still answer, or the answer given will still be passed on.

    Only while no run is at work on the thread: a resume that has started counts as ended.
    """
    if approval["status"] not in ("approved", "rejected"):
        return approval["status"] == "pending"
    metadata = approval.get("metadata") or {}
    return "resume_started_at" not in metadata and "resume_given_up_at" not in metadata


def _with_mark(mark: str) -> Callable[[dict[str, Any]], dict[str, Any] | None]:
    """For ``approval_dal.change``: this mark, unless the resume has begun."""
    def updates_for(approval: dict[str, Any]) -> dict[str, Any] | None:
        metadata = approval.get("metadata") or {}
        return None if "resume_started_at" in metadata else {"metadata": {**metadata, mark: _now()}}

    return updates_for


async def mark_queued(approval: dict[str, Any]) -> None:
    """A failure is only logged: without the mark the answer is queued again, harmlessly."""
    try:
        await approval_dal.change(approval["id"], _with_mark("resume_queued_at"))
    except Exception as exc:
        logger.warning(
            "Approval not marked as queued: approval=%s error=%s", approval["id"], type(exc).__name__,
        )


async def give_up(approval: dict[str, Any]) -> None:
    """Never queue this answer again."""
    await approval_dal.change(approval["id"], _with_mark("resume_given_up_at"))


async def give_up_unstarted(approval_id: str) -> None:
    """``give_up`` for an answer whose job ended before anything ran for it.

    Not a part of asking again, which may be impossible now. A failure is only
    logged: ``requeue_lost_resumes`` gives a stopped answer up too.
    """
    try:
        approval = await approval_dal.get_approval(approval_id)
        if approval and approval["status"] != "pending" and is_open(approval):
            await give_up(approval)
    except Exception as exc:
        logger.error("Answer not given up: approval=%s error=%s", approval_id, type(exc).__name__)


class ProgressUnknownError(Exception):
    """The database cannot say or store how far a resume got. Nothing has run: try again."""


async def mark_started(approval_id: str) -> None:
    """Store that the run begins. It must not begin when this raises, so also not when the approval was closed just now."""
    def updates_for(approval: dict[str, Any]) -> dict[str, Any] | None:
        if approval["status"] == "superseded":
            return None
        return {"metadata": {**(approval.get("metadata") or {}), "resume_started_at": _now()}}

    try:
        approval = await approval_dal.change(approval_id, updates_for)
    except Exception as exc:
        logger.warning(
            "Approval start not stored, nothing run: approval=%s error=%s",
            approval_id, type(exc).__name__,
        )
        raise ProgressUnknownError() from exc
    if not approval:
        raise ApprovalOutOfDateError()


async def begin(approval_id: str, thread_id: str) -> None:
    """``mark_started``, and take the question over from the run that asked it (``Hold.claim``).

    Nothing may begin when this raises: ``ApprovalOutOfDateError`` when the user
    stopped that run, ``RunStoppedError`` when this one. A stop from here on
    finds the run of the answer.
    """
    await mark_started(approval_id)
    try:
        await thread_lock.current(thread_id).claim()
    except Exception as exc:
        await unmark_started(approval_id)
        if isinstance(exc, RunStoppedError):
            raise
        if isinstance(exc, QuestionStoppedError):
            raise ApprovalOutOfDateError() from None
        logger.warning("Stop not checked, nothing run: approval=%s error=%s", approval_id, type(exc).__name__)
        raise ProgressUnknownError() from exc


async def unmark_started(approval_id: str) -> None:
    """The graph refused the answer, so nothing started after all. A failure is only logged."""
    try:
        await approval_dal.change(approval_id, lambda row: {
            "metadata": {k: v for k, v in (row.get("metadata") or {}).items() if k != "resume_started_at"},
        })
    except Exception as exc:
        logger.warning(
            "Approval start not taken back: approval=%s error=%s", approval_id, type(exc).__name__,
        )


async def _read(approval_id: str) -> dict[str, Any] | None:
    try:
        return await approval_dal.get_approval(approval_id)
    except Exception as exc:
        logger.warning("Approval not read: approval=%s error=%s", approval_id, type(exc).__name__)
        raise ProgressUnknownError() from exc


async def may_still_start(approval_id: str) -> bool:
    """Whether nothing ran for this answer and no other took its place. Raises when it cannot be read."""
    approval = await _read(approval_id)
    return bool(approval) and is_open(approval)


async def ensure_not_closed(approval_id: str) -> None:
    """Refuse an answer whose approval was closed while its job waited. Raises when it cannot be read.

    Before the thread is taken: that would ask the reviewer again.
    """
    approval = await _read(approval_id)
    if approval and approval["status"] == "superseded":
        raise ApprovalOutOfDateError((approval.get("metadata") or {}).get("closed_reason") or OUT_OF_DATE_MESSAGE)


async def mark_out_of_date(approval_id: str, reason: str) -> dict[str, Any] | None:
    """Close an answered approval whose pause ended before the answer arrived. ``reason`` is for the reviewer.

    Returns None, and changes nothing, when the answer did reach the workflow
    earlier and this is only a repeat.
    """
    def updates_for(approval: dict[str, Any]) -> dict[str, Any] | None:
        metadata = approval.get("metadata") or {}
        if "resume_started_at" in metadata:
            return None
        return {
            "status": "superseded", "metadata": {"closed_by": "out_of_date", **metadata, "closed_reason": reason},
        }

    return await approval_dal.change(approval_id, updates_for)
