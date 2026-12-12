"""Persist and deliver workflow interrupts for trigger channel executions."""

from __future__ import annotations

import uuid
from typing import Any

from app.dal import pending_interrupt_dal
from app.features.channels import channel_replier
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def store_and_notify_trigger_interrupt(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    workflow_id: str,
    result: dict[str, Any],
    event_payload: dict[str, Any],
) -> None:
    """Persist a pending interrupt and send the prompt to the sender."""
    interrupt_prompt = result.get("interrupt_prompt", "")
    interrupt_node = result.get("interrupt_node", "")
    thread_id = result.get("thread_id", "")
    notification_channel = result.get("notification_channel", "")
    wf_name = result.get("workflow_name", "")

    external_approval = {"slack", "approvals_page"}
    if notification_channel not in external_approval:
        await pending_interrupt_dal.create_interrupt({
            "id": str(uuid.uuid4()),
            "channel_id": channel_id,
            "channel_type": channel_type,
            "workflow_id": workflow_id,
            "thread_id": thread_id,
            "interrupt_prompt": interrupt_prompt,
            "interrupt_node": interrupt_node,
            "sender_key": sender_key,
            "event_payload": event_payload,
        })
    interrupt_content = result.get("interrupt_content")

    if notification_channel == "approvals_page":
        from app.features.approvals import approval_manager

        title = f"{wf_name} requires approval" if wf_name else (interrupt_prompt or "Approval Required")
        # create_approval is idempotent (deduplicates by workflow+thread+node),
        # so this is safe even if the executor already dispatched one.
        await approval_manager.create_approval(
            workflow_id=workflow_id,
            workflow_name=wf_name,
            thread_id=thread_id,
            node_name=interrupt_node,
            title=title,
            description=interrupt_content or "",
            operational_role_id=result.get("operational_role_id"),
            requested_by=result.get("requested_by"),
            interrupt_data=result,
            metadata=result.get("approval_metadata") or {},
        )
    elif notification_channel == "slack":
        from app.features.channels.slack_approval import send_approval_message

        await send_approval_message(
            slack_tool_id=result.get("slack_tool_id", ""),
            slack_channel_id=result.get("slack_channel_id", ""),
            prompt=interrupt_prompt,
            content=interrupt_content,
            thread_id=thread_id,
            workflow_id=workflow_id,
        )
    elif interrupt_prompt:
        question = (
            f"{interrupt_prompt}\n\n{interrupt_content}" if interrupt_content else interrupt_prompt
        )
        delivered = await channel_replier.send_channel_message(
            channel, channel_type, sender_key, question, event_payload,
        )
        if not delivered:
            logger.warning(
                "Question not delivered: channel=%s type=%s workflow=%s",
                channel_id, channel_type, workflow_id,
            )

    logger.info(
        "Stored pending interrupt: workflow=%s, thread=%s, sender=%s, channel=%s",
        workflow_id, thread_id, sender_key, notification_channel or channel_type,
    )
