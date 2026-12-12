"""Persist and deliver workflow interrupts for trigger channel executions."""

from __future__ import annotations

import uuid
from typing import Any

from app.dal import pending_interrupt_dal
from app.features.channels import channel_replier
from app.features.workflow.run_event_stream import was_thread_stopped
from app.utils.logger import get_logger

logger = get_logger(__name__)


# The executor has already created these approvals and sent the Slack message.
_APPROVAL_CHANNELS = {"slack", "approvals_page"}


NO_PROMPT = "Please provide additional information."  # for a question without a text


def question_id(thread_id: str, pause_id: str | None) -> str:
    """The id of a question's record: always the same for one pause, so that it is asked once."""
    return str(uuid.uuid5(uuid.NAMESPACE_OID, f"{thread_id}:{pause_id}") if pause_id else uuid.uuid4())


async def store_and_notify_trigger_interrupt(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    workflow_id: str,
    result: dict[str, Any],
    event_payload: dict[str, Any],
) -> None:
    """Persist a question for the sender and ask it, once. Approvals are not the sender's to answer.

    Nor is the question of a run that the user stopped. The flag is read after the
    question is stored, so a stop from before is always seen.
    """
    notification_channel = result.get("notification_channel", "")
    if notification_channel in _APPROVAL_CHANNELS:
        return

    interrupt_prompt = result.get("interrupt_prompt") or NO_PROMPT
    interrupt_content = result.get("interrupt_content")
    thread_id = result.get("thread_id", "")
    stored = await pending_interrupt_dal.create_interrupt({
        "id": question_id(thread_id, result.get("interrupt_id")),
        "channel_id": channel_id,
        "channel_type": channel_type,
        "workflow_id": workflow_id,
        "thread_id": thread_id,
        "interrupt_prompt": interrupt_prompt,
        "interrupt_node": result.get("interrupt_node") or "",
        "sender_key": sender_key,
        "event_payload": event_payload,
        "resolved": False,
    })
    if stored is None:
        logger.info("Question was asked before: thread=%s", thread_id)
        return
    if await was_thread_stopped(thread_id):
        await pending_interrupt_dal.resolve_interrupt(stored["id"])
        logger.info("Question not asked, its run was stopped: thread=%s", thread_id)
        return
    question = f"{interrupt_prompt}\n\n{interrupt_content}" if interrupt_content else interrupt_prompt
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
