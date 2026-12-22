"""ChannelReplier: sends messages directly to trigger channels.

Used to deliver interrupt prompts and workflow results to external
channels (Telegram, Slack) without going through the LLM agent loop.
"""

from typing import Any

import httpx

from app.features.channels import slack_client
from app.features.channels.channel_secrets import get_secret, scrub
from app.utils.config import get_telegram_api_url
from app.utils.logger import get_logger

logger = get_logger(__name__)

_HTTP_TIMEOUT = 30.0
_TELEGRAM_PART = 4000
_UPLOAD_TIMEOUT = 120.0
TELEGRAM_GROUPS = ("group", "supergroup")


def extract_sender_key(channel_type: str, event_payload: dict[str, Any]) -> str:
    """Who may answer what this message starts. Empty when nobody can tell: then nothing may run.

    In a Telegram group it is one person in that group, never by their name, which can be changed.
    """
    if channel_type == "telegram":
        chat_id, chat_type = event_payload.get("chat_id"), event_payload.get("chat_type")
        if chat_id and chat_type == "private":
            return str(chat_id)
        if chat_id and event_payload.get("from_id") and chat_type in TELEGRAM_GROUPS:
            return f"{chat_id}:{event_payload['from_id']}"
        return ""
    if channel_type == "slack":
        parts = [event_payload.get(k) for k in ("slack_channel", "thread_ts", "slack_user_id")]
        if all(isinstance(p, str) and p for p in parts):
            return ":".join(parts)
    return ""


async def send_channel_message(
    channel: dict[str, Any],
    channel_type: str,
    text: str,
    event_payload: dict[str, Any] | None = None,
    *,
    blocks: list[dict[str, Any]] | None = None,
) -> bool:
    """Send a plain-text message to the original sender on the trigger channel.

    ``blocks`` are for Slack, which shows them in the place of ``text``; both are escaped already then.

    Returns True on success, False on failure (logged but never raised).
    """
    try:
        if channel_type == "telegram":
            return await _send_telegram(channel, text, event_payload)
        if channel_type == "slack":
            return await _send_slack(channel, text, event_payload, blocks)
        logger.warning("Unsupported channel type for replier: %s", channel_type)
        return False
    except Exception as exc:
        logger.error(
            "channel_replier failed: type=%s, channel=%s, error=%s",
            channel_type, channel.get("id"), type(exc).__name__,
        )
        return False


async def send_channel_file(
    channel: dict[str, Any], channel_type: str, name: str, data: bytes, event_payload: dict[str, Any] | None = None,
) -> bool:
    """``send_channel_message`` for a file."""
    try:
        if channel_type == "telegram":
            return await _send_telegram_file(channel, name, data, event_payload)
        if channel_type == "slack":
            return await _send_slack_file(channel, name, data, event_payload)
        logger.warning("Unsupported channel type for files: %s", channel_type)
    except Exception as exc:
        logger.error(
            "File not sent: type=%s, channel=%s, error=%s", channel_type, channel.get("id"), type(exc).__name__,
        )
    return False


# ---------------------------------------------------------------------------
# Slack
# ---------------------------------------------------------------------------


def escape_slack(text: str) -> str:
    """Make ``text`` literal for Slack: no mentions, no links (``&`` first, then ``<``, ``>``)."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _fit(raw: str) -> list[str]:
    escaped = escape_slack(raw)
    if len(escaped) <= slack_client.MAX_TEXT_LENGTH or len(raw) < 2:
        return [escaped]
    middle = len(raw) // 2
    return _fit(raw[:middle]) + _fit(raw[middle:])


def _escaped_parts(text: str) -> list[str]:
    """Split first, escape after, so no part ends inside an entity."""
    return [piece for raw in slack_client.split_text(text) for piece in _fit(raw)]


def _slack_thread(channel: dict[str, Any], event_payload: dict[str, Any] | None) -> tuple[str, str, str] | None:
    """The token, the channel and the thread that the message came from. None when one is missing."""
    slack_channel = (event_payload or {}).get("slack_channel")
    thread_ts = (event_payload or {}).get("thread_ts")
    if not slack_channel or not thread_ts:
        logger.warning("No Slack thread to reply to for channel %s", channel.get("id"))
        return None
    bot_token = get_secret(channel, "bot_token")
    if not bot_token:
        logger.warning("No usable bot_token for Slack channel %s", channel.get("id"))
        return None
    return bot_token, slack_channel, thread_ts


async def _send_slack_file(
    channel: dict[str, Any], name: str, data: bytes, event_payload: dict[str, Any] | None,
) -> bool:
    if not (thread := _slack_thread(channel, event_payload)):
        return False
    bot_token, slack_channel, thread_ts = thread
    try:
        await slack_client.upload_file(bot_token, slack_channel, name, data, thread_ts=thread_ts)
    except slack_client.SlackError as exc:
        logger.warning("Slack took no file: channel=%s code=%s", channel.get("id"), exc.code)
        return False
    return True


async def _send_slack(
    channel: dict[str, Any],
    text: str,
    event_payload: dict[str, Any] | None,
    blocks: list[dict[str, Any]] | None = None,
) -> bool:
    """Reply in the thread the message came from. A failure is logged by code only."""
    if not (thread := _slack_thread(channel, event_payload)):
        return False
    bot_token, slack_channel, thread_ts = thread
    try:
        for part in [text] if blocks else _escaped_parts(text):
            await slack_client.post_message(bot_token, slack_channel, part, thread_ts=thread_ts, blocks=blocks)
    except slack_client.SlackError as exc:
        logger.error("Slack reply failed: channel=%s code=%s", channel.get("id"), exc.code)
        return False
    return True


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


def _telegram_parts(text: str) -> list[str]:
    """Parts that Telegram takes: it refuses a blank one, and counts an emoji as two characters."""
    parts = slack_client.split_text(text, _TELEGRAM_PART)
    if any(len(part) + sum(char > "\uffff" for char in part) > _TELEGRAM_PART for part in parts):
        parts = slack_client.split_text(text, _TELEGRAM_PART // 2)
    return [part for part in parts if part.strip()]


def _telegram_chat(channel: dict[str, Any], event_payload: dict[str, Any] | None) -> tuple[str, Any, int | None] | None:
    """The token, the chat that the message came from and the message to reply to. None when there is no chat or token."""
    chat_id = (event_payload or {}).get("chat_id")
    if not chat_id:
        logger.warning("No Telegram chat to reply to for channel %s", channel.get("id"))
        return None
    bot_token = get_secret(channel, "bot_token")
    if not bot_token:
        logger.warning("No usable bot_token for Telegram channel %s", channel.get("id"))
        return None
    message_id = (event_payload or {}).get("message_id")
    return bot_token, chat_id, int(message_id) if message_id else None


async def _send_telegram_file(
    channel: dict[str, Any], name: str, data: bytes, event_payload: dict[str, Any] | None,
) -> bool:
    """As a reply: in a group with topics only that brings it to the topic of the message."""
    if not (chat := _telegram_chat(channel, event_payload)):
        return False
    bot_token, chat_id, reply_to = chat
    async with httpx.AsyncClient(timeout=_UPLOAD_TIMEOUT) as client:
        resp = await client.post(
            f"{get_telegram_api_url()}/bot{bot_token}/sendDocument",
            data={"chat_id": str(chat_id), **({"reply_to_message_id": str(reply_to)} if reply_to else {})},
            files={"document": (name, data)},
        )
    if resp.json().get("ok"):
        return True
    logger.warning("Telegram took no file: channel=%s status=%s", channel.get("id"), resp.status_code)
    return False


async def _send_telegram(
    channel: dict[str, Any],
    text: str,
    event_payload: dict[str, Any] | None,
) -> bool:
    """Reply in the chat the message came from."""
    if not (chat := _telegram_chat(channel, event_payload)):
        return False
    bot_token, chat_id, reply_to = chat

    # Telegram refuses more than 4096 characters per message.
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        for index, part in enumerate(_telegram_parts(text)):
            payload: dict[str, Any] = {"chat_id": chat_id, "text": part}
            if reply_to is not None and index == 0:
                payload["reply_to_message_id"] = reply_to
            resp = await client.post(
                f"{get_telegram_api_url()}/bot{bot_token}/sendMessage",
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
