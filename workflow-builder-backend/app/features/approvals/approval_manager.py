"""Business logic for the approvals system."""

import uuid
from datetime import datetime, timezone
from typing import Any

from app.dal import approval_dal, operational_role_dal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


class ApprovalNotFoundError(WorkflowBuilderError):
    def __init__(self, approval_id: str):
        super().__init__(f"Approval '{approval_id}' not found", status_code=404)


class ApprovalAlreadyResolvedError(WorkflowBuilderError):
    """Someone answered first. ``approval`` is the row as it stands."""

    def __init__(self, approval: dict[str, Any]):
        self.approval = approval
        super().__init__(
            f"Approval '{approval['id']}' is already {approval['status']}", status_code=409,
        )


class ApprovalNotQueuedError(WorkflowBuilderError):
    def __init__(self) -> None:
        super().__init__(
            "Your answer could not be passed on to the workflow. Please try again.",
            status_code=503,
        )


async def create_approval(
    *,
    workflow_id: str,
    workflow_name: str,
    thread_id: str,
    node_name: str,
    title: str,
    description: str,
    operational_role_id: str | None,
    requested_by: str | None,
    interrupt_data: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a new pending approval record when a workflow hits an approval interrupt.

    A row still pending for the same workflow, thread and node is returned
    instead, with ``reused`` set.
    """
    existing = await approval_dal.get_pending_approval_for_context(
        workflow_id=workflow_id,
        thread_id=thread_id,
        node_name=node_name,
    )
    if existing:
        logger.info(
            "Reusing pending approval: id=%s workflow=%s thread=%s node=%s",
            existing["id"], workflow_id, thread_id, node_name,
        )
        return {**existing, "reused": True}

    data: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "workflow_id": workflow_id,
        "workflow_name": workflow_name,
        "thread_id": thread_id,
        "node_name": node_name,
        "title": title,
        "description": description,
        "status": "pending",
        "interrupt_data": interrupt_data,
        "metadata": metadata or {},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if operational_role_id:
        data["operational_role_id"] = operational_role_id
    if requested_by:
        data["requested_by"] = requested_by

    row = await approval_dal.create_approval(data)
    logger.info(
        "Approval created: id=%s workflow=%s thread=%s operational_role_id=%s",
        row["id"], workflow_id, thread_id, data.get("operational_role_id"),
    )
    return row


async def resolve_approval(
    approval_id: str,
    decision: str,
    user_id: str | None,
    feedback: str | None = None,
    resolved_via: str | None = None,
    slack_user_id: str | None = None,
) -> dict[str, Any]:
    """Mark an approval as approved or rejected and queue the workflow's resume.

    The first answer wins, wherever it is given: later ones get
    ``ApprovalAlreadyResolvedError`` and queue nothing. ``resolved_via`` and the
    Slack user who clicked are kept in the approval's metadata. If the resume
    cannot be queued, the approval is opened again and
    ``ApprovalNotQueuedError`` is raised.
    """
    row = await approval_dal.get_approval(approval_id)
    if not row:
        raise ApprovalNotFoundError(approval_id)
    if row["status"] != "pending":
        raise ApprovalAlreadyResolvedError(row)

    metadata = row.get("metadata") or {}
    updates: dict[str, Any] = {
        "status": decision,
        "resolved_at": datetime.now(timezone.utc).isoformat(),
        "metadata": {
            **metadata,
            **({"resolved_via": resolved_via} if resolved_via else {}),
            **({"slack_user_id": slack_user_id} if slack_user_id else {}),
        },
    }
    if user_id:
        updates["resolved_by"] = user_id
    if feedback:
        updates["feedback"] = feedback

    updated = await approval_dal.resolve_if_pending(approval_id, updates)
    if not updated:
        current = await approval_dal.get_approval(approval_id)
        if not current:
            raise ApprovalNotFoundError(approval_id)
        raise ApprovalAlreadyResolvedError(current)

    try:
        run_id = await _enqueue_workflow_resume(updated, decision, feedback)
    except Exception as exc:
        logger.error(
            "Resume not queued after approval: approval=%s error=%s",
            approval_id, type(exc).__name__,
        )
        await _reopen(approval_id, decision, metadata)
        raise ApprovalNotQueuedError() from None
    if run_id:
        updated["run_id"] = run_id
    return updated


async def _reopen(approval_id: str, decision: str, metadata: dict[str, Any]) -> None:
    """Let the approval be answered again. A failure is logged, never raised."""
    try:
        reopened = await approval_dal.reopen(approval_id, decision, metadata)
    except Exception as exc:
        logger.error(
            "Approval not reopened, its workflow stays paused: approval=%s error=%s",
            approval_id, type(exc).__name__,
        )
        return
    if not reopened:
        logger.error("Approval not reopened, the row has changed: approval=%s", approval_id)


async def get_approvals_for_user(user_id: str | None) -> dict[str, list[dict[str, Any]]]:
    """Return categorised approvals for the current user."""
    role_ids: list[str] = []
    if user_id:
        memberships = await operational_role_dal.get_roles_for_user(user_id)
        role_ids = [m["role_id"] for m in memberships]

    to_give = await approval_dal.list_pending_for_roles(role_ids) if role_ids else []
    to_receive = await approval_dal.list_requested_by(user_id) if user_id else []
    done = await approval_dal.list_done_for_user(user_id or "", role_ids)
    requester_names = await _get_requester_names(to_give, to_receive, done)
    to_give = _attach_requester_names(to_give, requester_names)
    to_receive = _attach_requester_names(to_receive, requester_names)
    done = _attach_requester_names(done, requester_names)

    logger.debug(
        "get_approvals_for_user: user_id=%s role_ids=%s "
        "to_give=%d to_receive=%d done=%d",
        user_id, role_ids, len(to_give), len(to_receive), len(done),
    )

    return {
        "to_give": to_give,
        "to_receive": to_receive,
        "done": done,
    }


async def _get_requester_names(*approval_lists: list[dict[str, Any]]) -> dict[str, str]:
    requester_ids: set[str] = set()
    for approvals in approval_lists:
        for approval in approvals:
            requested_by = approval.get("requested_by")
            if requested_by:
                requester_ids.add(str(requested_by))

    if not requester_ids:
        return {}

    return await approval_dal.get_usernames_for_user_ids(list(requester_ids))


def _attach_requester_names(
    approvals: list[dict[str, Any]],
    requester_names: dict[str, str],
) -> list[dict[str, Any]]:
    if not approvals:
        return approvals
    if not requester_names:
        return approvals

    enriched: list[dict[str, Any]] = []
    for approval in approvals:
        requested_by = approval.get("requested_by")
        if requested_by:
            approval = {
                **approval,
                "requested_by_name": requester_names.get(str(requested_by)),
            }
        enriched.append(approval)
    return enriched


async def _enqueue_workflow_resume(
    approval: dict[str, Any],
    decision: str,
    feedback: str | None = None,
) -> str | None:
    """Enqueue the workflow resume so events are published to a Redis Stream.

    Returns the ``run_id`` that the frontend can subscribe to for real-time
    updates, or ``None`` when the approval names no workflow run. Raises when
    the queue does not accept the job.
    """
    from app.features.queue.queue_manager import enqueue_user_resume

    workflow_id = approval.get("workflow_id", "")
    thread_id = approval.get("thread_id", "")
    if not workflow_id or not thread_id:
        logger.warning("Cannot resume workflow: missing workflow_id or thread_id in approval %s", approval["id"])
        return None

    if decision == "approved":
        human_input = "approved"
    elif feedback:
        human_input = f"rejected: {feedback}"
    else:
        human_input = "rejected"

    # Both ids come from the approval: if the queue stored the job but its reply
    # was lost, answering again finds that job instead of adding a second one.
    run_id = str(approval["id"]).replace("-", "")
    requested_by = approval.get("requested_by")
    await enqueue_user_resume(
        run_id=run_id,
        workflow_id=workflow_id,
        thread_id=thread_id,
        human_input=human_input,
        user_id=str(requested_by) if requested_by else None,
        job_id=f"approval_resume:{approval['id']}",
    )
    logger.info(
        "Workflow resume enqueued after approval: approval=%s decision=%s thread=%s run_id=%s",
        approval["id"], decision, thread_id, run_id,
    )
    return run_id
