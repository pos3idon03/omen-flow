"""Business logic for the approvals system.

An approval belongs to one pause of one run: ``interrupt_data["interrupt_id"]``
is the pause it was shown for, and an answer may reach no other. An approval
whose pause ended another way has the status ``superseded``.
"""

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any

from app.dal import approval_dal, operational_role_dal
from app.features.approvals import approval_expiry, approval_resume
from app.features.approvals.approval_formatter import is_too_long
from app.features.auth import user_contacts
from app.features.auth.context import AuthContext
from app.features.queue.queue_manager import QueueReplyLostError
from app.features.workflow import agent_history, pause_gate, thread_lock
from app.features.workflow.run_event_stream import is_thread_stopped, terminal_status
from app.features.workflow.run_publisher import publish_event
from app.utils.errors import (
    NO_QUESTION_WAITING,
    OUT_OF_DATE_MESSAGE,
    ActionTooLongError,
    ApprovalOutOfDateError,
    CodeNotApprovedError,
    WorkflowBuilderError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Slack waits three seconds for a click to be acknowledged. The worker checks
# the pause again, so an answer is never passed on unchecked.
PAUSE_CHECK_SECONDS = 1.5

# Why an approval was closed (``closed_by``), and whether the run that asked has ended with it. With the
# other reasons it goes on: ``answered_elsewhere`` (on the run of the other answer) and ``plan_went_on``.
_RUN_HAS_ENDED = {"plan_stopped", "plan_ended"}
_RUN_MAY_HAVE_ENDED = {"out_of_date", "new_pause"}  # see ``_is_run_over``
_STOPPED_MESSAGE = "This run was stopped."
_GRAPH_RUN = "graph_run_id"  # in the metadata: the "run_id" in the state of the run that asked


class ApprovalNotFoundError(WorkflowBuilderError):
    def __init__(self, approval_id: str):
        super().__init__(f"Approval '{approval_id}' not found", status_code=404)


class ApprovalNotAllowedError(WorkflowBuilderError):
    def __init__(self) -> None:
        super().__init__("You are not allowed to answer this approval", status_code=403)


class ApprovalAlreadyResolvedError(WorkflowBuilderError):
    """Someone answered first. ``approval`` is the row as it stands."""

    code = NO_QUESTION_WAITING

    def __init__(self, approval: dict[str, Any]):
        self.approval = approval
        super().__init__(f"This request was already {approval['status']}.", status_code=409)


class ApprovalNotQueuedError(WorkflowBuilderError):
    def __init__(self) -> None:
        super().__init__(
            "Your answer could not be passed on. Please try again.",
            status_code=503,
        )


def _as_uuid(value: str | None) -> str | None:
    """``value`` if a UUID column can hold it. The user id of local development cannot."""
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def _pause_of(approval: dict[str, Any]) -> str | None:
    return (approval.get("interrupt_data") or {}).get("interrupt_id")


def _not_pending(approval: dict[str, Any]) -> WorkflowBuilderError:
    if approval["status"] == "superseded":
        return ApprovalOutOfDateError((approval.get("metadata") or {}).get("closed_reason") or OUT_OF_DATE_MESSAGE)
    if approval_expiry.is_expired(approval):
        return ApprovalOutOfDateError(approval_expiry.EXPIRED_MESSAGE)
    return ApprovalAlreadyResolvedError(approval)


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
    """Create a new pending approval record when a workflow or an agent hits an approval interrupt.

    ``workflow_id`` is the agent's id when ``metadata`` says so (see ``approval_resume.target_of``).
    ``interrupt_data`` names the pause. Its own open row is returned instead,
    with ``reused`` set: an answered one first, whose answer is still on its way
    to the run. The run's other pending rows are closed, because the run no
    longer waits for them. The caller holds the thread. A new row gets the
    deadline that ``interrupt_data`` asks for, unless nobody was there for the
    last ones of its node in this run. A reused one keeps its own.
    """
    rows = await approval_dal.list_for_thread(workflow_id, thread_id)
    still_open = [
        row for row in rows
        if _pause_of(row) == interrupt_data["interrupt_id"] and approval_resume.is_open(row)
    ]
    existing = min(still_open, key=lambda row: row["status"] == "pending", default=None)
    for row in rows:
        if row["status"] == "pending" and row is not existing:
            await _supersede(row, "new_pause")
    if existing:
        logger.info(
            "Reusing open approval: id=%s status=%s thread=%s",
            existing["id"], existing["status"], thread_id,
        )
        return {**existing, "reused": True}

    requester = _as_uuid(requested_by) if requested_by else None
    if requested_by and not requester:
        logger.warning("Approval created without its requester, not a UUID: thread=%s", thread_id)

    now, graph_run = datetime.now(timezone.utc), await _graph_run(thread_id)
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
        "metadata": {**(metadata or {}), **graph_run},
        "created_at": now.isoformat(),
    }
    expires_at = approval_expiry.deadline(interrupt_data.get(approval_expiry.PERIOD_KEY), now)
    if expires_at and approval_expiry.is_unattended([
        row for row in rows if row["node_name"] == node_name and _may_be_of_run(row, graph_run)
    ]):
        logger.warning("Nobody answers, so the next approval has no deadline: thread=%s", thread_id)
    elif expires_at:
        data["expires_at"] = expires_at
    if operational_role_id:
        data["operational_role_id"] = operational_role_id
    if requester:
        data["requested_by"] = requester

    row = await approval_dal.create_approval(data)
    logger.info(
        "Approval created: id=%s workflow=%s thread=%s operational_role_id=%s",
        row["id"], workflow_id, thread_id, data.get("operational_role_id"),
    )
    return row


async def _supersede(approval: dict[str, Any], closed_by: str, reason: str = "") -> bool:
    """Close a pending approval without an answer. False when it was answered just before.

    Whoever answers it later is told ``reason``, and so is the screen that waits for it.
    """
    closed = await approval_dal.resolve_if_pending(approval["id"], {
        "status": "superseded",
        "resolved_at": datetime.now(timezone.utc).isoformat(),
        "metadata": _closed(approval, closed_by, reason),
    })
    if closed is None:
        return False
    await _tell_waiting_screen(closed, closed_by, reason)
    return True


async def _tell_waiting_screen(approval: dict[str, Any], closed_by: str, reason: str) -> None:
    """End the stream on which the app waits for the answer, unless the run goes on. A failure is only logged.

    Only for the one who closed a pending approval: that happens once, and nobody else writes to
    this stream before an answer.
    """
    run_id = approval_resume.run_id_of(approval)
    try:
        async with asyncio.timeout(PAUSE_CHECK_SECONDS):
            over = closed_by in _RUN_HAS_ENDED or (
                closed_by in _RUN_MAY_HAVE_ENDED and await _is_run_over(approval)
            )
            if over and not await terminal_status(run_id):
                default = _STOPPED_MESSAGE if closed_by == "plan_stopped" else OUT_OF_DATE_MESSAGE
                # This run never began, so only here it is known that the files are of its turn.
                files = await agent_history.files_of_turn(approval["thread_id"]) if closed_by in _RUN_HAS_ENDED else []
                await publish_event(run_id, {
                    "type": "terminated", "thread_id": approval["thread_id"], "message": reason or default,
                    **({"attachments": files} if files else {}),
                })
    except Exception as exc:
        logger.error("App not told of a closed approval: approval=%s error=%s", approval["id"], type(exc).__name__)


async def _graph_run(thread_id: str) -> dict[str, str]:
    """Which run the thread has now, for the metadata of its approval. Empty when that cannot be read."""
    try:
        run_id = (await pause_gate.state_of(thread_id)).get("run_id")
    except Exception as exc:
        logger.warning("Run of an approval not read: thread=%s error=%s", thread_id, type(exc).__name__)
        return {}
    return {_GRAPH_RUN: run_id} if run_id else {}


def _may_be_of_run(approval: dict[str, Any], graph_run: dict[str, str]) -> bool:
    """Whether this run made it. Yes when either of the two is not recorded."""
    recorded = (approval.get("metadata") or {}).get(_GRAPH_RUN)
    return not recorded or not graph_run or recorded == graph_run[_GRAPH_RUN]


async def _is_run_over(approval: dict[str, Any]) -> bool:
    """Whether the run that asked has certainly ended. Raises, or says no, when nobody can tell.

    A newer request has taken its thread, or nobody works there and nothing waits.
    """
    thread_id = approval["thread_id"]
    run_now = (await pause_gate.state_of(thread_id)).get("run_id")
    if not run_now:
        return False
    if (approval.get("metadata") or {}).get(_GRAPH_RUN, run_now) != run_now:
        return True
    return not await thread_lock.holder_of(thread_id) and not await pause_gate.waits(thread_id)


def _closed(approval: dict[str, Any], closed_by: str, reason: str) -> dict[str, Any]:
    return {
        **(approval.get("metadata") or {}), "closed_by": closed_by, **({"closed_reason": reason} if reason else {}),
    }


async def close_for_plan(plan_run_id: str, closed_by: str, reason: str) -> None:
    """Close what a plan that has ended asked for, also an answer that has not reached its agent yet."""
    await _close_open(await approval_dal.list_for_plan(plan_run_id), closed_by, reason)


async def close_for_thread(thread_id: str, closed_by: str, reason: str = "") -> None:
    """``close_for_plan`` for the run on this thread, which was stopped."""
    await _close_open(await approval_dal.list_on_thread(thread_id), closed_by, reason)


async def _close_open(rows: list[dict[str, Any]], closed_by: str, reason: str = "") -> None:
    for row in rows:
        if row["status"] == "pending" and await _supersede(row, closed_by, reason):
            continue
        await approval_dal.change(row["id"], lambda current: {
            "status": "superseded", "metadata": _closed(current, closed_by, reason),
        } if approval_resume.is_open(current) else None)


async def _current_pause(approval: dict[str, Any]) -> str:
    """The id of the pause this approval was made for, if the run still waits there.

    Closes the approval and raises ``ApprovalOutOfDateError`` when it does not.
    When that cannot be found out in time, the recorded id is returned and the
    worker decides.
    """
    try:
        pause = await asyncio.wait_for(
            pause_gate.find_waiting_pause(
                approval["thread_id"], approval.get("interrupt_data") or {},
            ),
            PAUSE_CHECK_SECONDS,
        )
    except Exception as exc:
        logger.warning(
            "Pause not checked before the answer: approval=%s error=%s",
            approval["id"], type(exc).__name__,
        )
        recorded = _pause_of(approval)
        if not recorded:  # from before pauses were recorded: never pass it on unchecked
            raise ApprovalNotQueuedError() from None
        return recorded
    if pause is None:
        await _supersede(approval, "out_of_date")
        raise ApprovalOutOfDateError()
    return pause.id


async def _ensure_not_stopped(approval: dict[str, Any]) -> None:
    """Refuse an answer to a run that the user stopped, also when ending its question failed until now."""
    from app.features.workflow import stop

    try:
        stopped = await asyncio.wait_for(is_thread_stopped(approval["thread_id"]), PAUSE_CHECK_SECONDS)
    except Exception as exc:
        logger.warning("Stop not checked: approval=%s error=%s", approval["id"], type(exc).__name__)
        raise ApprovalNotQueuedError() from None
    if not stopped:
        return
    try:
        await asyncio.wait_for(stop.finish_stop(approval["thread_id"]), PAUSE_CHECK_SECONDS)
    except Exception as exc:
        logger.warning("Stopped run not ended: approval=%s error=%s", approval["id"], type(exc).__name__)
    raise ApprovalOutOfDateError()


async def _ensure_nothing_cut_off(approval: dict[str, Any]) -> None:
    """Refuse an answer when another approved action of that moment may have run and its step failed.

    The run is ended now, if that failed until now. When nobody can tell in time the worker decides, as for the pause.
    """
    from app.features.workflow import stop

    try:
        async with asyncio.timeout(PAUSE_CHECK_SECONDS):
            if not await pause_gate.cut_off_actions(approval["thread_id"]):
                return
            note = await stop.finish_cut_off(approval["thread_id"])
    except Exception as exc:
        logger.warning("Failed steps not checked: approval=%s error=%s", approval["id"], type(exc).__name__)
        return
    if note:
        raise ApprovalOutOfDateError(stop.why_refused(note))


async def _ensure_plan_waits(approval: dict[str, Any]) -> None:
    """Refuse an answer that the plan behind the approval no longer waits for.

    When that cannot be found out in time the worker decides, as for the pause.
    An answer that is certainly not wanted is refused, also when nobody can say why.
    """
    from app.features.agents import waiting_steps

    plan_run_id = (approval.get("metadata") or {}).get("plan_run_id")
    if not plan_run_id:
        return
    try:
        wanted = await asyncio.wait_for(waiting_steps.close_if_unwanted(approval), PAUSE_CHECK_SECONDS)
    except Exception as exc:
        logger.warning(
            "Plan not checked before the answer: approval=%s error=%s", approval["id"], type(exc).__name__,
        )
        return
    if wanted:
        return
    try:
        went_on = await asyncio.wait_for(waiting_steps.goes_on(plan_run_id), PAUSE_CHECK_SECONDS)
    except Exception as exc:
        logger.warning("Plan not read: approval=%s error=%s", approval["id"], type(exc).__name__)
        await _supersede(approval, "out_of_date")
        raise ApprovalOutOfDateError() from None
    reason = waiting_steps.WENT_ON if went_on else waiting_steps.PLAN_ENDED
    await _supersede(approval, "plan_went_on" if went_on else "plan_ended", reason)
    raise ApprovalOutOfDateError(reason)


async def _ensure_code_approved(approval: dict[str, Any]) -> None:
    """Refuse an answer while its workflow has code that nobody has approved: it could not go on. The approval stays open.

    When the workflow cannot be read in time the worker decides, as for the pause.
    """
    from app.features.code_steps import ensure_all_approved
    from app.features.workflow.workflow_manager import get_manifest

    if approval_resume.target_of(approval) != "workflow":
        return
    try:
        async with asyncio.timeout(PAUSE_CHECK_SECONDS):
            ensure_all_approved((await get_manifest(approval["workflow_id"]))["nodes"])
    except CodeNotApprovedError:
        raise
    except Exception as exc:
        logger.warning(
            "Code not checked before the answer: approval=%s error=%s", approval["id"], type(exc).__name__,
        )


def _ensure_shown_whole(approval: dict[str, Any], resolved_via: str | None) -> None:
    """Refuse to approve what the reviewer could not see in full where they answered. It stays open."""
    from app.features.channels import slack_approval

    metadata = approval.get("metadata")
    refusal = ActionTooLongError() if is_too_long(metadata) else None
    if resolved_via == "slack":
        refusal = slack_approval.why_not_approved(approval.get("interrupt_data") or {}, metadata)
    if refusal:
        raise refusal


async def _close_others(approval: dict[str, Any], pause: str) -> None:
    """Leave this approval as the only one of its pause that can be answered.

    Closes it and raises ``ApprovalOutOfDateError`` when another one has been
    answered and that answer is still on its way to the run.
    """
    for row in await approval_dal.list_for_thread(approval["workflow_id"], approval["thread_id"]):
        if row["id"] == approval["id"] or _pause_of(row) != pause or not approval_resume.is_open(row):
            continue
        if row["status"] != "pending" or not await _supersede(row, "answered_elsewhere"):
            await _supersede(approval, "answered_elsewhere")
            await _ask_if_nobody_is(approval, pause)
            raise ApprovalOutOfDateError()


async def _refused(approval: dict[str, Any]) -> WorkflowBuilderError:
    """``_not_pending``, after making sure that a reviewer is still asked.

    Two answers at once to two approvals of one pause can close each other.
    """
    if (approval.get("metadata") or {}).get("closed_by") == "answered_elsewhere":
        await _ask_if_nobody_is(approval, _pause_of(approval))
    return _not_pending(approval)


async def _ask_if_nobody_is(approval: dict[str, Any], pause: str | None) -> None:
    """Ask the reviewer again when no approval of the pause is open any more."""
    from app.features.workflow import reviewer_questions

    rows = await approval_dal.list_for_thread(approval["workflow_id"], approval["thread_id"])
    if not any(_pause_of(row) == pause and approval_resume.is_open(row) for row in rows):
        await reviewer_questions.repair_question(approval["thread_id"])


async def resolve_in_app(
    approval_id: str, decision: str, ctx: AuthContext, feedback: str | None = None,
) -> dict[str, Any]:
    """``resolve_approval`` for a signed-in caller, who must be allowed to answer."""
    approval = await approval_dal.get_approval(approval_id)
    if not approval:
        raise ApprovalNotFoundError(approval_id)
    if not await _may_answer(approval, ctx):
        raise ApprovalNotAllowedError()
    answered = await resolve_approval(approval_id, decision, ctx.user_id, feedback, resolved_via="app")
    await _name_roles([answered])
    return answered


async def _may_answer(approval: dict[str, Any], ctx: AuthContext) -> bool:
    """Members of the approval's role; builders and above when it has none."""
    if ctx.unrestricted:
        return True
    role_id = approval.get("operational_role_id")
    if not role_id:
        return ctx.can_mutate_workflows()
    return str(role_id) in await _role_ids(_as_uuid(ctx.user_id))


async def _role_ids(user_id: str | None) -> list[str]:
    if not user_id:
        return []
    return [str(m["role_id"]) for m in await operational_role_dal.get_roles_for_user(user_id)]


async def resolve_approval(
    approval_id: str,
    decision: str,
    user_id: str | None,
    feedback: str | None = None,
    resolved_via: str | None = None,
    slack_user_id: str | None = None,
) -> dict[str, Any]:
    """Mark an approval as approved or rejected and queue the workflow's resume.

    Callers check first who may answer. The first answer wins, wherever it is
    given: later ones get ``ApprovalAlreadyResolvedError`` and queue nothing.
    ``ApprovalOutOfDateError`` means that the run no longer waits for this
    approval, that another approval of the same pause was answered, or that it
    has expired: from its deadline on a person can only reject.
    ``ActionTooLongError`` means that it can only be rejected (there), and
    ``CodeNotApprovedError`` that it cannot be answered yet.
    ``resolved_via`` ("app", "slack", or "expired" when nobody answered) and
    the Slack user who clicked are kept in the metadata.
    If the resume was certainly not queued, the approval is opened again and
    ``ApprovalNotQueuedError`` is raised. If that is uncertain the decision
    stands, and the scheduler queues the same job again.
    """
    row = await approval_dal.get_approval(approval_id)
    if not row:
        raise ApprovalNotFoundError(approval_id)
    if row["status"] != "pending":
        raise await _refused(row)
    await _ensure_plan_waits(row)  # first, as it can say best why the answer comes too late
    pause = await _current_pause(row)
    await _ensure_not_stopped(row)
    await _ensure_nothing_cut_off(row)
    if decision == "approved" and approval_expiry.is_late(row):
        raise ApprovalOutOfDateError(approval_expiry.EXPIRED_MESSAGE)  # the scheduler closes it
    await _ensure_code_approved(row)
    if decision == "approved":
        _ensure_shown_whole(row, resolved_via)
    await _close_others(row, pause)

    metadata = row.get("metadata") or {}
    updates: dict[str, Any] = {
        "status": decision,
        "resolved_at": datetime.now(timezone.utc).isoformat(),
        "interrupt_data": {**(row.get("interrupt_data") or {}), "interrupt_id": pause},
        "metadata": {
            **metadata,
            **({"resolved_via": resolved_via} if resolved_via else {}),
            **({"slack_user_id": slack_user_id} if slack_user_id else {}),
        },
    }
    if resolver := _as_uuid(user_id):
        updates["resolved_by"] = resolver
    if feedback:
        updates["feedback"] = feedback

    updated = await approval_dal.resolve_if_pending(approval_id, updates)
    if not updated:
        current = await approval_dal.get_approval(approval_id)
        if not current:
            raise ApprovalNotFoundError(approval_id)
        raise await _refused(current)

    try:
        await approval_resume.queue_resume(updated)
    except QueueReplyLostError as exc:
        logger.error(
            "Approval resume not confirmed, it will be queued again: approval=%s error=%s",
            approval_id, exc,
        )
    except Exception as exc:
        logger.error(
            "Resume not queued after approval: approval=%s error=%s",
            approval_id, type(exc).__name__,
        )
        await _reopen(approval_id, decision, metadata)
        raise ApprovalNotQueuedError() from None
    return {**updated, "run_id": approval_resume.run_id_of(updated)}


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


async def get_approvals_for_user(ctx: AuthContext) -> dict[str, list[dict[str, Any]]]:
    """Return categorised approvals for the caller.

    Approvals without an operational role are for builders and above to give.
    """
    user_id = _as_uuid(ctx.user_id)
    role_ids = await _role_ids(user_id)

    to_give = await approval_dal.list_pending_for_roles(role_ids) if role_ids else []
    if ctx.can_mutate_workflows():
        to_give = sorted(
            to_give + await approval_dal.list_pending_without_role(),
            key=lambda row: row.get("created_at") or "",
        )
    to_receive = await approval_dal.list_requested_by(user_id) if user_id else []
    done = await approval_dal.list_done_for_user(user_id, role_ids)
    await _name_requesters(to_give + to_receive + done)
    await _name_roles(to_give + to_receive + done)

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


async def _name_roles(approvals: list[dict[str, Any]]) -> None:
    """Add the name of the role that may answer, with one query for all. It is only shown: a failure is logged."""
    role_ids = {str(row["operational_role_id"]) for row in approvals if row.get("operational_role_id")}
    if not role_ids:
        return
    try:
        names = await operational_role_dal.get_role_names(sorted(role_ids))
    except Exception as exc:
        logger.warning("Roles of approvals not named: error=%s", type(exc).__name__)
        return
    for row in approvals:
        row["operational_role_name"] = names.get(str(row.get("operational_role_id")))


async def _name_requesters(approvals: list[dict[str, Any]]) -> None:
    """Add the name and the email address of who sent each. It checks no rights: only for rows that the reader may see."""
    user_ids = {str(row["requested_by"]) for row in approvals if row.get("requested_by")}
    if not user_ids:
        return
    contacts = await user_contacts.contacts_of(sorted(user_ids))
    for row in approvals:
        name, email = contacts.get(str(row.get("requested_by")), ("", ""))
        row["requested_by_name"], row["requested_by_email"] = name or None, email or None


async def names_of(approval: dict[str, Any]) -> tuple[str | None, str | None]:
    """The names of who sent it and of the role that may answer, each None when not known. No email address."""
    row = dict(approval)
    await _name_requesters([row])
    await _name_roles([row])
    return row.get("requested_by_name"), row.get("operational_role_name")
