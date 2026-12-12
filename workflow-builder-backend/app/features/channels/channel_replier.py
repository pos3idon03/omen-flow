"""ChannelReplier: sends messages directly to trigger channels.

Used to deliver interrupt prompts and workflow results to external
channels (Telegram, Slack) without going through the LLM agent loop.
"""

from typing import Any

import httpx

from app.features.channels import slack_client
from app.features.channels.channel_secrets import get_secret, scrub
from app.utils.logger import get_logger

logger = get_logger(__name__)

TELEGRAM_BOT_API = "https://api.telegram.org"
_HTTP_TIMEOUT = 30.0


def extract_sender_key(channel_type: str, event_payload: dict[str, Any]) -> str:
    """Derive a stable sender identifier from the trigger event payload."""
    if channel_type == "telegram":
        return str(event_payload.get("chat_id", ""))
    if channel_type == "slack":
        parts = [event_payload.get(k) for k in ("slack_channel", "thread_ts", "slack_user_id")]
        if all(isinstance(p, str) and p for p in parts):
            return ":".join(parts)
    return ""


async def send_channel_message(
    channel: dict[str, Any],
    channel_type: str,
    recipient_key: str,
    text: str,
    event_payload: dict[str, Any] | None = None,
) -> bool:
    """Send a plain-text message to the original sender on the trigger channel.

    Returns True on success, False on failure (logged but never raised).
    """
    try:
        if channel_type == "telegram":
            return await _send_telegram(channel, recipient_key, text, event_payload)
        if channel_type == "slack":
            return await _send_slack(channel, text, event_payload)
        logger.warning("Unsupported channel type for replier: %s", channel_type)
        return False
    except Exception as exc:
        logger.error(
            "channel_replier failed: type=%s, recipient=%s, error=%s",
            channel_type, recipient_key, type(exc).__name__,
        )
        return False


# ---------------------------------------------------------------------------
# Slack
# ---------------------------------------------------------------------------


async def _send_slack(
    channel: dict[str, Any],
    text: str,
    event_payload: dict[str, Any] | None,
) -> bool:
    """Reply in the thread the message came from. A failure is logged by code only."""
    slack_channel = (event_payload or {}).get("slack_channel")
    thread_ts = (event_payload or {}).get("thread_ts")
    if not slack_channel or not thread_ts:
        logger.warning("No Slack thread to reply to for channel %s", channel.get("id"))
        return False
    bot_token = get_secret(channel, "bot_token")
    if not bot_token:
        logger.warning("No usable bot_token for Slack channel %s", channel.get("id"))
        return False
    try:
        await slack_client.post_message(bot_token, slack_channel, text, thread_ts=thread_ts)
    except slack_client.SlackError as exc:
        logger.error("Slack reply failed: channel=%s code=%s", channel.get("id"), exc.code)
        return False
    return True


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


async def _send_telegram(
    channel: dict[str, Any],
    chat_id: str,
    text: str,
    event_payload: dict[str, Any] | None,
) -> bool:
    bot_token = get_secret(channel, "bot_token")
    if not bot_token:
        logger.warning("No usable bot_token for Telegram channel %s", channel.get("id"))
        return False

    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if event_payload and event_payload.get("message_id"):
        payload["reply_to_message_id"] = int(event_payload["message_id"])

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{TELEGRAM_BOT_API}/bot{bot_token}/sendMessage",
            json=payload,
        )
        body = resp.json()
        if not body.get("ok"):
            logger.error(
                "Telegram sendMessage failed: %s",
                scrub(str(body.get("description")), bot_token),
            )
            return False

    logger.info("Telegram reply sent to chat_id=%s", chat_id)
    return True
