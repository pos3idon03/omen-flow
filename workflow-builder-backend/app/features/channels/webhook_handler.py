"""WebhookHandler: processes inbound Telegram updates.

Routes through the global trigger channel routing agent via a persistent
Redis/arq job queue.
"""

import re
from typing import Any

from app.dal import trigger_channel_dal
from app.features.channels import attachment_fetcher, channel_manager, channel_replier, rate_limit_notice
from app.features.channels.channel_secrets import get_secret
from app.features.queue import queue_manager
from app.features.workflow.channel_liaison_flow import start_attachment_summary_gate
from app.features.workflow.workflows_liaison_internal import needs_attachment_summary
from app.utils.errors import BackpressureError, RateLimitExceededError
from app.utils.logger import get_logger

logger = get_logger(__name__)

WRITE_AS_YOURSELF = "Please write as yourself, not as a channel or anonymous admin."


async def _enqueue_routed_or_attachment_gate(
    channel: dict[str, Any],
    channel_type: str,
    incoming_message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
    attachments: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """If attachments lack a user description, ask on-channel; else enqueue routing job."""
    att = attachments or []
    if att and needs_attachment_summary(att, None).needs_context:
        sender_key = channel_replier.extract_sender_key(channel_type, event_payload)
        if sender_key:
            return await start_attachment_summary_gate(
                channel,
                str(channel["id"]),
                channel_type,
                sender_key,
                incoming_message,
                event_payload,
                att,
            )
    try:
        result = await queue_manager.enqueue_workflow_trigger(
            channel["id"], channel_type, incoming_message,
            sender_info, event_payload,
            attachments=attachments or None,
        )
    except RateLimitExceededError:
        await rate_limit_notice.tell_sender(channel, channel_type, event_payload)
        return {"status": "rate_limited", "channel_id": channel["id"]}
    except BackpressureError:
        return {"status": "overloaded", "detail": "queue is full"}
    return {"status": "accepted", "channel_id": channel["id"], "job_id": result["job_id"]}


async def _refuse_not_a_person(channel: dict[str, Any], event_payload: dict[str, Any]) -> dict[str, Any]:
    """Ask to write as oneself. It counts as a message for the rate limit."""
    try:
        await queue_manager.ensure_within_limits(channel["id"], "telegram", event_payload)
    except RateLimitExceededError:
        await rate_limit_notice.tell_sender(channel, "telegram", event_payload)
        return {"status": "rate_limited", "channel_id": channel["id"]}
    await channel_replier.send_channel_message(
        channel, "telegram", event_payload["chat_id"], WRITE_AS_YOURSELF, event_payload,
    )
    return {"status": "ignored", "detail": "not written by a person"}


async def _without_bot_name(channel: dict[str, Any], tg_message: dict[str, Any], text: str) -> str:
    """``text`` without the mentions of this bot, as "@thebot yes" is a yes. Unchanged when its name is not known."""
    if not any(entity.get("type") == "mention" for entity in tg_message.get("entities") or []):
        return text
    name = await channel_manager.telegram_bot_name(channel)
    if not name:
        return text
    return re.sub(rf"(?<!\w)@{re.escape(name)}(?!\w)[,:]?", "", text, flags=re.IGNORECASE).strip()


async def handle_telegram_webhook(
    webhook_secret: str, payload: dict[str, Any],
) -> dict[str, Any]:
    """Process a Telegram Bot API update.

    Only plain messages are routed; any other update type (callback
    queries, edited messages, ...) is ignored. In a group only messages of
    persons are: nobody can tell who writes as a channel or as an anonymous admin.
    """
    tg_message = payload.get("message", {})
    if not tg_message:
        return {"status": "ignored", "detail": "no message in update"}

    chat, sender = tg_message.get("chat") or {}, tg_message.get("from") or {}
    in_group = chat.get("type") in channel_replier.TELEGRAM_GROUPS
    # Telegram puts a bot of its own into "from" for these, so this comes before the check for bots.
    not_a_person = in_group and bool(tg_message.get("sender_chat") or not sender.get("id"))
    if sender.get("is_bot") and not not_a_person:
        return {"status": "ignored", "detail": "bot message skipped"}

    channel = await trigger_channel_dal.get_by_event_key("telegram", webhook_secret)
    if not channel:
        logger.warning("No active Telegram channel for this webhook secret")
        return {"status": "ignored", "detail": "no matching channel"}

    text = tg_message.get("text", "")
    if in_group and not text and not attachment_fetcher.has_telegram_file(tg_message):
        return {"status": "ignored", "detail": "nothing was written"}  # somebody joined, for example

    chat_id = str(chat.get("id", ""))
    from_user = sender.get("username", "unknown")
    message_id = str(tg_message.get("message_id", ""))
    event_payload = {
        "chat_id": chat_id,
        "chat_type": chat.get("type", ""),
        "from_id": str(sender.get("id") or ""),
        "from": from_user,
        "text": text,
        "message_id": message_id,
    }
    if not_a_person:
        return await _refuse_not_a_person(channel, event_payload)
    if not channel_replier.extract_sender_key("telegram", event_payload):
        return {"status": "ignored", "detail": "no sender"}

    if in_group:
        text = event_payload["text"] = await _without_bot_name(channel, tg_message, text)
    sender_info = {
        "chat_id": chat_id,
        "from": from_user,
        "message_id": message_id,
    }

    tg_attachments: list[dict[str, Any]] = []
    bot_token = get_secret(channel, "bot_token")
    if bot_token:
        tg_attachments = await attachment_fetcher.fetch_telegram_attachments(
            bot_token, tg_message,
        )
    if in_group and not text and not tg_attachments:
        return {"status": "ignored", "detail": "nothing was written"}

    return await _enqueue_routed_or_attachment_gate(
        channel, "telegram", text, sender_info, event_payload, tg_attachments or None,
    )
