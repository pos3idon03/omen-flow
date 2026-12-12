"""Channel-side liaison HITL: attachment gate, confirm / pick / clarify state machine."""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.dal import pending_route_selection_dal
from app.features.channels import channel_replier
from app.features.workflow import run_origin, workflow_executor
from app.features.workflow.workflows_liaison_internal import (
    fetch_candidate_workflows,
    liaison_result_to_matches,
    needs_attachment_summary,
    route_with_liaison_llm,
    to_liaison_refs,
)
from app.features.workflow.workflows_liaison_internal.types import RoutingContextInput
from app.utils.errors import RunStoppedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

STATE_ATTACHMENT = "awaiting_attachment_summary"
STATE_CONFIRM = "awaiting_confirm"
STATE_PICK = "awaiting_pick"
def _format_confirm_message(primary: dict[str, str], alts: list[dict[str, str]]) -> str:
    lines = [
        f"Suggested workflow: {primary['name']}",
        primary.get("description", "") or "",
        "",
        "Reply YES to run this workflow, NO to see other options, or send "
        "CLARIFY: followed by what you need (we will suggest workflows again).",
    ]
    if alts:
        lines.append("")
        lines.append("Other candidates: " + ", ".join(a["name"] for a in alts))
    return "\n".join(line for line in lines if line is not None)


def _format_pick_message(alternatives: list[dict[str, str]]) -> str:
    lines = ["Pick a workflow by number:"]
    for i, a in enumerate(alternatives[:3], start=1):
        desc = (a.get("description") or "").strip()
        short = (desc[:120] + "…") if len(desc) > 120 else desc
        lines.append(f"{i}) {a['name']}" + (f" — {short}" if short else ""))
    lines.append("")
    lines.append("Send 1, 2, or 3 (or the workflow UUID).")
    return "\n".join(lines)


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
    has_origin = bool(sender_key) and await _record_origin(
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
    if result.get("interrupted") and sender_key:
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
        response_text = result.get("agent_response", result.get("response", ""))
        if response_text and response_text != run_origin.NO_RESPONSE and sender_key:
            await channel_replier.send_channel_message(
                channel, channel_type, sender_key, response_text, event_payload,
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
) -> dict[str, Any]:
    """Run liaison LLM, persist awaiting_confirm, notify user. Returns status dict."""
    workflows = await fetch_candidate_workflows(channel_type, None)
    if not workflows:
        return {"status": "no_workflows", "matched": []}

    refs = to_liaison_refs(workflows)
    llm_cfg = channel.get("llm_config_id")
    result = await route_with_liaison_llm(
        channel=channel_type,
        user_message=message,
        workflows=refs,
        llm_config_id=str(llm_cfg) if llm_cfg else None,
        attachment_summaries=attachment_summary,
        routing_context=routing_context,
        activity_source="routing",
        activity_actor="routing_agent",
    )
    matched, alts = liaison_result_to_matches(workflows, result)
    if not matched:
        return {"status": "no_match", "matched": []}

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
        channel, channel_type, sender_key, text, event_payload,
    )
    return {
        "status": "pending_confirmation",
        "pending_id": row["id"],
        "matched": [matched["id"]],
    }


async def try_handle_pending_selection(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
) -> dict[str, Any] | None:
    """If sender has a pending liaison row, consume or advance it. None = no pending."""
    if not sender_key:
        return None

    pending = await pending_route_selection_dal.get_active_for_sender(channel_id, sender_key)
    if not pending:
        return None

    state = pending["state"]
    payload = pending.get("payload") or {}

    if state == STATE_ATTACHMENT:
        summary = message.strip()
        if not summary:
            await channel_replier.send_channel_message(
                channel, channel_type, sender_key,
                "Please send a short description of what the attachment contains.",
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
            )

        if reply in {"yes", "y", "ok", "accept", "sure", "go"}:
            primary = payload.get("primary") or {}
            wf_id = primary.get("id")
            if not wf_id:
                if not await pending_route_selection_dal.claim_pending(pending["id"]):
                    return {"status": "already_handled"}
                return {"status": "error", "detail": "missing primary workflow"}
            if not await pending_route_selection_dal.claim_pending(pending["id"]):
                return {"status": "already_handled"}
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

        if reply in {"no", "n", "reject", "cancel"}:
            alts = payload.get("alternatives") or []
            if not alts:
                if not await pending_route_selection_dal.claim_pending(pending["id"]):
                    return {"status": "already_handled"}
                await channel_replier.send_channel_message(
                    channel, channel_type, sender_key,
                    "No alternative workflows were suggested. Send a new message to try again.",
                    event_payload,
                )
                return {"status": "rejected_no_alternatives"}

            if not await pending_route_selection_dal.update_pending_if_open(
                pending["id"], STATE_CONFIRM,
                {"state": STATE_PICK, "payload": {**payload, "alternatives": alts}},
            ):
                return {"status": "already_handled"}
            pick_text = _format_pick_message(alts)
            await channel_replier.send_channel_message(
                channel, channel_type, sender_key, pick_text, event_payload,
            )
            return {"status": "awaiting_pick"}

        await channel_replier.send_channel_message(
            channel, channel_type, sender_key,
            "Reply YES to run the suggested workflow, NO for alternatives, or CLARIFY: …",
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
                channel, channel_type, sender_key,
                "Send 1, 2, or 3 to pick a workflow from the list.",
                event_payload,
            )
            return {"status": "awaiting_pick"}

        if not await pending_route_selection_dal.claim_pending(pending["id"]):
            return {"status": "already_handled"}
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
    gate = needs_attachment_summary(attachments, None)
    prompt = gate.prompt_for_user or (
        "Please briefly describe what the attached file(s) contain."
    )
    await channel_replier.send_channel_message(
        channel, channel_type, sender_key, prompt, event_payload,
    )
    return {"status": "awaiting_attachment_summary", "pending_id": row["id"]}
