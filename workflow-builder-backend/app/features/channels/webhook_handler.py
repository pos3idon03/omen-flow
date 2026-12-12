"""WebhookHandler: processes inbound Telegram updates.

Routes through the global trigger channel routing agent via a persistent
Redis/arq job queue.
"""

from typing import Any

from app.dal import trigger_channel_dal
from app.features.channels import attachment_fetcher, channel_replier, rate_limit_notice
from app.features.channels.channel_secrets import get_secret
from app.features.queue import queue_manager
from app.features.workflow.channel_liaison_flow import start_attachment_summary_gate
from app.features.workflow.workflows_liaison_internal import needs_attachment_summary
from app.utils.errors import BackpressureError, RateLimitExceededError
from app.utils.logger import get_logger

logger = get_logger(__name__)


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


async def handle_telegram_webhook(
    webhook_secret: str, payload: dict[str, Any],
) -> dict[str, Any]:
    """Process a Telegram Bot API update.

    Only plain messages are routed; any other update type (callback
    queries, edited messages, ...) is ignored.
    """
    tg_message = payload.get("message", {})
    if not tg_message:
        return {"status": "ignored", "detail": "no message in update"}

    is_bot = tg_message.get("from", {}).get("is_bot", False)
    if is_bot:
        return {"status": "ignored", "detail": "bot message skipped"}

    channel = await trigger_channel_dal.get_by_event_key("telegram", webhook_secret)
    if not channel:
        logger.warning("No active Telegram channel for this webhook secret")
        return {"status": "ignored", "detail": "no matching channel"}

    chat_id = str(tg_message.get("chat", {}).get("id", ""))
    from_user = tg_message.get("from", {}).get("username", "unknown")
    text = tg_message.get("text", "")
    message_id = str(tg_message.get("message_id", ""))

    sender_info = {
        "chat_id": chat_id,
        "from": from_user,
        "message_id": message_id,
    }
    event_payload = {
        "chat_id": chat_id,
        "from": from_user,
        "text": text,
        "message_id": message_id,
    }

    tg_attachments: list[dict[str, Any]] = []
    bot_token = get_secret(channel, "bot_token")
    if bot_token:
        tg_attachments = await attachment_fetcher.fetch_telegram_attachments(
            bot_token, tg_message,
        )

    return await _enqueue_routed_or_attachment_gate(
        channel, "telegram", text, sender_info, event_payload, tg_attachments or None,
    )
