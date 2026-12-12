"""Tell a sender once per window that their messages were dropped by a rate limit."""

from typing import Any

from app.features.channels import channel_replier
from app.features.queue import rate_limiter
from app.utils.logger import get_logger

logger = get_logger(__name__)

MESSAGE = "You're sending messages faster than I can handle. Please wait a minute and try again."


async def tell_sender(channel: dict[str, Any], channel_type: str, event_payload: dict[str, Any]) -> None:
    """Reply with ``MESSAGE`` unless this sender was told within the current window. Never raises."""
    try:
        subject = rate_limiter.limit_subject(channel_type, event_payload)
        if not subject or not await rate_limiter.claim_notice(str(channel["id"]), subject):
            return
        key = channel_replier.extract_sender_key(channel_type, event_payload)
        await channel_replier.send_channel_message(channel, channel_type, key, MESSAGE, event_payload)
    except Exception as exc:
        logger.warning("Rate limit notice not sent: channel=%s error=%s", channel.get("id"), type(exc).__name__)
