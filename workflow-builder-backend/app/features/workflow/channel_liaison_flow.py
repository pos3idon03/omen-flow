"""Channel-side liaison HITL: attachment gate, confirm / pick / clarify state machine."""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.dal import pending_route_selection_dal
from app.features.auth import owner_rights, ownership
from app.features.auth.context import AuthContext
from app.features.channels import channel_replier
from app.features.decisions.decision_service import DecisionFailedError, NoDecisionModelError
from app.features.workflow import run_origin, workflow_executor
from app.features.workflow.agent_text import NOTHING_TO_SHOW
from app.features.workflow.workflows_liaison_internal import (
    fetch_candidate_workflows,
    liaison_result_to_matches,
    needs_attachment_summary,
    route_with_liaison_llm,
    to_liaison_refs,
)
from app.features.workflow.workflows_liaison_internal import decision_route
from app.features.workflow.workflows_liaison_internal.types import RoutingContextInput
from app.utils.answer_words import DECLINES, STARTS
from app.utils.errors import PIIDetectedError, RunStoppedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

STATE_ATTACHMENT = "awaiting_attachment_summary"
STATE_CONFIRM = "awaiting_confirm"
STATE_PICK = "awaiting_pick"
_WITH_CODE = "shown_with_code"  # in the payload of a row

NOT_ALLOWED_MESSAGE = "You are no longer allowed to run this workflow, so nothing was done."


def _format_confirm_message(primary: dict[str, str], alts: list[dict[str, str]], code: str = "") -> str:
    """``code`` names the proposal when something else waits for the sender too."""
    replies = (
        f'Reply "yes {code}" to run this one, "no {code}" to see other options, or "{code} CLARIFY:" followed by '
        "what you need (we will suggest workflows again)."
    ) if code else (
        "Reply YES to run this workflow, NO to see other options, or send "
        "CLARIFY: followed by what you need (we will suggest workflows again)."
    )
    lines = [
        f"Suggested workflow: {primary['name']}",
        primary.get("description", "") or "",
        "",
        replies,
    ]
    if alts:
        lines.append("")
        lines.append("Other candidates: " + ", ".join(a["name"] for a in alts))
    return "\n".join(line for line in lines if line is not None)


def _format_pick_message(alternatives: list[dict[str, str]], rights: AuthContext, code: str = "") -> str:
    """Without what ``rights`` do not allow. The others keep their number: the sender may answer an older message."""
    lines = ["Pick a workflow by number:"]
    for i, a in enumerate(alternatives[:3], start=1):
        if not rights.can_run_workflow(a.get("id", "")):
            continue
        desc = (a.get("description") or "").strip()
        short = (desc[:120] + "…") if len(desc) > 120 else desc
        lines.append(f"{i}) {a['name']}" + (f" — {short}" if short else ""))
    lines.append("")
    lines.append(f'Reply "{code}" followed by 1, 2 or 3.' if code else "Send 1, 2, or 3 (or the workflow UUID).")
    return "\n".join(lines)


def _allowed(workflows: list[dict[str, str]] | None, rights: AuthContext) -> list[dict[str, str]]:
    return [one for one in workflows or [] if rights.can_run_workflow(one.get("id", ""))]


def _may_be_shown(pending: dict[str, Any], rights: AuthContext) -> bool:
    payload = pending.get("payload") or {}
    if pending["state"] == STATE_PICK:
        return bool(_allowed((payload.get("alternatives") or [])[:3], rights))
    if pending["state"] == STATE_CONFIRM:
        return rights.can_run_workflow((payload.get("primary") or {}).get("id", ""))
    return True


def _describe_pending(pending: dict[str, Any], rights: AuthContext, code: str) -> str:
    """What a pending row asks the sender, who has to name it with ``code`` if there is one."""
    payload = pending.get("payload") or {}
    if pending["state"] == STATE_ATTACHMENT:
        how = f'\n\nReply "{code}" followed by the description.' if code else ""
        return _ask_for_summary(payload.get("attachments")) + how
    if pending["state"] == STATE_PICK:
        return _format_pick_message(payload.get("alternatives") or [], rights, code)
    return _format_confirm_message(
        {"name": "", **(payload.get("primary") or {})}, _allowed(payload.get("alternatives"), rights), code,
    )


async def show_pending(
    channel: dict[str, Any],
    channel_type: str,
    pending: dict[str, Any],
    event_payload: dict[str, Any],
    rights: AuthContext,
    code: str = "",
) -> bool:
    """Send a pending row to the sender again, and store whether it was shown with a ``code``.

    False when ``rights`` allow nothing of it any more. Then it is closed instead.
    """
    if not _may_be_shown(pending, rights):
        await pending_route_selection_dal.claim_pending(pending["id"])
        return False

    async def remember() -> None:
        payload = {**(pending.get("payload") or {}), _WITH_CODE: bool(code)}
        await pending_route_selection_dal.update_pending_if_open(pending["id"], pending["state"], {"payload": payload})

    if code:  # before it is sent: a yes must not count when this fails
        await remember()
    delivered = await channel_replier.send_channel_message(
        channel, channel_type, _describe_pending(pending, rights, code), event_payload,
    )
    if delivered and not code:
        await remember()
    return True


async def refuse(
    channel: dict[str, Any], channel_type: str, event_payload: dict[str, Any],
) -> dict[str, Any]:
    """Tell the sender that they may not run the workflow (any more)."""
    await channel_replier.send_channel_message(channel, channel_type, NOT_ALLOWED_MESSAGE, event_payload)
    return {"status": "not_allowed"}


def _ask_for_summary(attachments: list[dict[str, Any]] | None) -> str:
    gate = needs_attachment_summary(attachments, None)
    return gate.prompt_for_user or "Please briefly describe what the attached file(s) contain."


def _normalize_reply(text: str) -> str:
    return (text or "").strip().lower()


async def _execute_selected(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    workflow_id: str,
    event_payload: dict[str, Any],
    attachments: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    channel_meta: dict[str, str] = {
        "_channel_id": str(channel.get("id", "")),
        "_channel_type": channel_type,
    }
    trigger_user_id = channel.get("user_id")
    logger.info(
        "Trigger execution: channel=%s user_id=%s", channel_id, trigger_user_id,
    )
    thread_id, run_id = workflow_executor.new_trigger_thread_id(), workflow_executor.new_graph_run_id()
    await ownership.record(thread_id, trigger_user_id)
    has_origin = await _record_origin(
        channel, channel_id, channel_type, sender_key, workflow_id, event_payload, thread_id, run_id,
    )
    try:
        result = await workflow_executor.execute_from_trigger(
            workflow_id, channel_type, event_payload,
            channel_meta=channel_meta,
            attachments=attachments,
            requester_user_id=trigger_user_id,
            thread_id=thread_id,
            run_id=run_id,
        )
    except RunStoppedError as exc:
        exc.sender_told = has_origin and not await run_origin.flow_may_tell(thread_id)
        raise
    except BaseException:  # cut off, it may have asked its reviewer just before
        if has_origin:
            await run_origin.flow_may_tell(thread_id)
        raise
    if result.get("interrupted"):
        from app.features.workflow.interrupt_notify import (
            store_and_notify_trigger_interrupt,
        )

        await store_and_notify_trigger_interrupt(
            channel, channel_id, channel_type, sender_key,
            workflow_id, result, event_payload,
        )
    else:
        if has_origin:
            await run_origin.clear_origin(thread_id)
        await channel_replier.send_channel_message(
            channel, channel_type, run_origin.reply_of(result) or NOTHING_TO_SHOW, event_payload,
        )
    return {
        "workflow_id": workflow_id,
        "response": result.get("response", ""),
        "steps_executed": result.get("steps_executed", 0),
        "interrupted": result.get("interrupted", False),
    }


async def _record_origin(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    workflow_id: str,
    event_payload: dict[str, Any],
    thread_id: str,
    run_id: str,
) -> bool:
    """Before the run starts, so that an approval given at once finds it. The run starts without it too."""
    try:
        await run_origin.record_origin(
            thread_id=thread_id, run_id=run_id, workflow_id=workflow_id,
            channel_id=channel_id, channel_type=channel_type,
            sender_key=sender_key, event_payload=event_payload, channel_owner=channel.get("user_id"),
        )
        return True
    except Exception as exc:
        logger.error("Origin not stored: thread=%s error=%s", thread_id, type(exc).__name__)
        return False


async def propose_route_and_persist(
    *,
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    message: str,
    event_payload: dict[str, Any],
    attachments: list[dict[str, Any]] | None,
    attachment_summary: str | None,
    routing_context: RoutingContextInput | None,
    rights: AuthContext,
    workflows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Choose a workflow of what ``rights`` allow, persist awaiting_confirm, notify user. Returns status dict.

    The decision model of the settings chooses, also between one workflow and none. Without one, or when it fails,
    the liaison LLM of the channel chooses. Without that too the status is ``no_model``. When the guard blocks the
    message it is ``blocked``: no other model gets it.

    ``workflows`` are the candidates when the caller fetched them already.
    Without a workflow for it, the result holds the ``message`` and ``attachments``, for whoever answers it instead.
    The caller tells the sender why nothing was proposed.
    """
    def no_route(status: str) -> dict[str, Any]:
        return {"status": status, "matched": [], "message": message, "attachments": attachments}

    if workflows is None:
        workflows = await fetch_candidate_workflows(channel_type, rights.runnable_workflow_ids())
    if not workflows:
        return no_route("no_workflows")

    try:
        result = await decision_route.route_with_decision_model(workflows, message)
        logger.info("Routing by the decision model: channel=%s workflow=%s", channel_id, result.primary_workflow_id)
    except PIIDetectedError:
        logger.warning("Routing refused, the guard blocks the message: channel=%s", channel_id)
        return no_route("blocked")
    except (NoDecisionModelError, DecisionFailedError) as exc:
        log = logger.info if isinstance(exc, NoDecisionModelError) else logger.warning
        log("Routing by the liaison LLM: channel=%s (%s)", channel_id, type(exc).__name__)
        llm_cfg = channel.get("llm_config_id")
        if not llm_cfg:
            logger.warning("Channel %s has no LLM config; cannot route", channel_id)
            return no_route("no_model")
        result = await route_with_liaison_llm(
            channel=channel_type,
            user_message=message,
            workflows=to_liaison_refs(workflows),
            llm_config_id=str(llm_cfg),
            attachment_summaries=attachment_summary,
            routing_context=routing_context,
            activity_source="routing",
            activity_actor="routing_agent",
        )
    matched, alts = liaison_result_to_matches(workflows, result)
    if not matched:
        return no_route("no_match")

    payload: dict[str, Any] = {
        "primary": matched,
        "alternatives": alts,
        "original_message": message,
        "event_payload": event_payload,
        "attachments": attachments or [],
        "attachment_summary": attachment_summary or "",
    }
    row = await pending_route_selection_dal.create_pending({
        "id": str(uuid.uuid4()),
        "channel_id": channel_id,
        "channel_type": channel_type,
        "sender_key": sender_key,
        "state": STATE_CONFIRM,
        "payload": payload,
        "resolved": False,
    })

    text = _format_confirm_message(matched, alts)
    await channel_replier.send_channel_message(
        channel, channel_type, text, event_payload,
    )
    return {
        "status": "pending_confirmation",
        "pending_id": row["id"],
        "matched": [matched["id"]],
    }


async def handle_pending_selection(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    pending: dict[str, Any],
    message: str,
    event_payload: dict[str, Any],
    *,
    by_code: bool = False,
) -> dict[str, Any] | None:
    """Consume or advance this liaison row of the sender with their ``message``. None for an unknown state.

    A yes to a proposal that was shown with a code counts only ``by_code``: it may be meant for something else.
    When the rights of the owner cannot be checked, the row stays open for another try.
    """
    rights = await owner_rights.of_channel(channel)
    state = pending["state"]
    payload = pending.get("payload") or {}

    if state == STATE_ATTACHMENT:
        summary = message.strip()
        if not summary:
            await channel_replier.send_channel_message(
                channel, channel_type, "Please send a short description of what the attachment contains.",
                event_payload,
            )
            return {"status": "awaiting_attachment_summary"}

        if not await pending_route_selection_dal.claim_pending(pending["id"]):
            return {"status": "already_handled"}
        draft = str(payload.get("draft_message", ""))
        combined = f"{draft}\n\nAttachment summary:\n{summary}".strip()
        att = payload.get("attachments") or []
        return await propose_route_and_persist(
            channel=channel,
            channel_id=channel_id,
            channel_type=channel_type,
            sender_key=sender_key,
            message=combined,
            event_payload=payload.get("event_payload") or event_payload,
            attachments=att if isinstance(att, list) else None,
            attachment_summary=summary,
            routing_context=None,
            rights=rights,
        )

    if state == STATE_CONFIRM:
        reply = _normalize_reply(message)
        clarify_m = re.match(r"^\s*clarify\s*:\s*(.+)$", message, re.IGNORECASE | re.DOTALL)
        if clarify_m:
            notes = clarify_m.group(1).strip()
            if not await pending_route_selection_dal.claim_pending(pending["id"]):
                return {"status": "already_handled"}
            primary = payload.get("primary") or {}
            rc = RoutingContextInput(
                user_message=str(payload.get("original_message", "")),
                prior_suggested_workflow_id=primary.get("id"),
                prior_suggested_workflow_name=primary.get("name"),
                clarification_notes=notes,
            )
            orig = str(payload.get("original_message", ""))
            combined_msg = f"{orig}\n\nClarification: {notes}"
            return await propose_route_and_persist(
                channel=channel,
                channel_id=channel_id,
                channel_type=channel_type,
                sender_key=sender_key,
                message=combined_msg,
                event_payload=payload.get("event_payload") or event_payload,
                attachments=payload.get("attachments"),
                attachment_summary=str(payload.get("attachment_summary") or ""),
                routing_context=rc,
                rights=rights,
            )

        if reply in STARTS:
            if payload.get(_WITH_CODE) and not by_code:
                if await show_pending(channel, channel_type, pending, event_payload, rights):
                    return {"status": "awaiting_confirm"}
                return await refuse(channel, channel_type, event_payload)
            primary = payload.get("primary") or {}
            wf_id = primary.get("id")
            if not wf_id:
                if not await pending_route_selection_dal.claim_pending(pending["id"]):
                    return {"status": "already_handled"}
                return {"status": "error", "detail": "missing primary workflow"}
            if not await pending_route_selection_dal.claim_pending(pending["id"]):
                return {"status": "already_handled"}
            if not rights.can_run_workflow(str(wf_id)):
                return await refuse(channel, channel_type, event_payload)
            exec_result = await _execute_selected(
                channel, channel_id, channel_type, sender_key, str(wf_id),
                payload.get("event_payload") or event_payload,
                payload.get("attachments"),
            )
            return {
                "status": "routed",
                "matched": [str(wf_id)],
                "results_count": 1,
                "execution": exec_result,
            }

        if reply in DECLINES:
            alts = _allowed(payload.get("alternatives"), rights)
            if not alts:
                if not await pending_route_selection_dal.claim_pending(pending["id"]):
                    return {"status": "already_handled"}
                await channel_replier.send_channel_message(
                    channel, channel_type, "No alternative workflows were suggested. Send a new message to try again.",
                    event_payload,
                )
                return {"status": "rejected_no_alternatives"}

            if not await pending_route_selection_dal.update_pending_if_open(
                pending["id"], STATE_CONFIRM,
                {"state": STATE_PICK, "payload": {**payload, "alternatives": alts}},
            ):
                return {"status": "already_handled"}
            pick_text = _format_pick_message(alts, rights)
            await channel_replier.send_channel_message(
                channel, channel_type, pick_text, event_payload,
            )
            return {"status": "awaiting_pick"}

        await channel_replier.send_channel_message(
            channel, channel_type, "Reply YES to run the suggested workflow, NO for alternatives, or CLARIFY: …",
            event_payload,
        )
        return {"status": "awaiting_confirm"}

    if state == STATE_PICK:
        alts = payload.get("alternatives") or []
        choice = message.strip()
        wid: str | None = None
        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < min(3, len(alts)):
                wid = str(alts[idx].get("id", ""))
        if not wid:
            for a in alts:
                if a.get("id") and str(a["id"]) in message:
                    wid = str(a["id"])
                    break
        if not wid:
            await channel_replier.send_channel_message(
                channel, channel_type, "Send 1, 2, or 3 to pick a workflow from the list.",
                event_payload,
            )
            return {"status": "awaiting_pick"}

        if not await pending_route_selection_dal.claim_pending(pending["id"]):
            return {"status": "already_handled"}
        if not rights.can_run_workflow(wid):
            return await refuse(channel, channel_type, event_payload)
        exec_result = await _execute_selected(
            channel, channel_id, channel_type, sender_key, wid,
            payload.get("event_payload") or event_payload,
            payload.get("attachments"),
        )
        return {
            "status": "routed",
            "matched": [wid],
            "results_count": 1,
            "execution": exec_result,
        }

    return None


async def start_attachment_summary_gate(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    message: str,
    event_payload: dict[str, Any],
    attachments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Ask user for attachment description; persist pending row."""
    row = await pending_route_selection_dal.create_pending({
        "id": str(uuid.uuid4()),
        "channel_id": channel_id,
        "channel_type": channel_type,
        "sender_key": sender_key,
        "state": STATE_ATTACHMENT,
        "payload": {
            "draft_message": message,
            "attachments": attachments,
            "event_payload": event_payload,
        },
        "resolved": False,
    })
    await channel_replier.send_channel_message(
        channel, channel_type, _ask_for_summary(attachments), event_payload,
    )
    return {"status": "awaiting_attachment_summary", "pending_id": row["id"]}
