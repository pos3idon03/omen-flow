"""A personal bot answers only its owner, whom it knows by the sender of a one-time code.

A bot token says nothing about who writes to the bot, and anybody who finds its
name can. So the app shows the owner a code, and whoever sends it to the bot in a
private chat is the owner from then on (``SENDER_FIELD`` in the config of the
channel). Everybody else gets one short sentence, and nothing starts. A bot that
was connected before this existed has no known sender either.

The code is kept in Redis, encrypted, until it was used or its time is over. It is
never logged: a message with it is not queued either. Shared bots know no owner
and answer everybody.
"""

import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from app.dal import trigger_channel_dal
from app.features.channels import channel_manager, channel_replier
from app.features.channels.channel_secrets import SENDER_FIELD
from app.features.queue import queue_manager, rate_limiter
from app.features.queue.redis_pool import redis_manager
from app.utils.encryption import decrypt_value, encrypt_value
from app.utils.errors import RateLimitExceededError
from app.utils.logger import get_logger

logger = get_logger(__name__)

CODE_PREFIX = "pairing_code:"
CODE_TTL_SECONDS = 30 * 60
CODE_BYTES = 16  # 128 bits. Telegram takes up to 64 letters, digits, "_" and "-" in a link
NOT_YOURS = "This bot answers only its owner. If it is yours, send it the code from your connected accounts in a private chat."
PAIRED = "This bot is connected to you now. It answers nobody else."

_SENDER = {"telegram": "from_id", "slack": "slack_user_id"}  # in the payload of a message
_WITH_CODE = {
    "telegram": re.compile(r"/start\s+([A-Za-z0-9_-]{1,64})\s*"),
    "slack": re.compile(rf"\s*(?i:connect\s+)?([0-9a-f]{{{2 * CODE_BYTES}}})\s*"),
}


def needs_pairing(channel: dict[str, Any]) -> bool:
    return _is_personal(channel) and not (channel.get("config") or {}).get(SENDER_FIELD)


def _is_personal(channel: dict[str, Any]) -> bool:
    return channel.get("user_id") is not None


def may_write(channel: dict[str, Any], channel_type: str, event_payload: dict[str, Any]) -> bool:
    """Whether the sender of this message may use the bot."""
    if not _is_personal(channel):
        return True
    owner = (channel.get("config") or {}).get(SENDER_FIELD)
    return bool(owner) and owner == event_payload.get(_SENDER[channel_type])


async def new_code(channel: dict[str, Any]) -> None:
    """Make a code for this bot. An older one does not work any more."""
    until = datetime.now(UTC) + timedelta(seconds=CODE_TTL_SECONDS)
    value = f"{until.isoformat()}|{encrypt_value(secrets.token_hex(CODE_BYTES))}"
    await redis_manager.redis.set(f"{CODE_PREFIX}{channel['id']}", value, ex=CODE_TTL_SECONDS)


async def _open_code(channel: dict[str, Any]) -> tuple[str, str]:
    """The code that works now, and until when. Empty without one."""
    try:
        stored = await redis_manager.redis.get(f"{CODE_PREFIX}{channel['id']}")
        until, _, code = (stored or "").partition("|")
        return (decrypt_value(code), until) if code else ("", "")
    except Exception as exc:  # no Redis, or ENCRYPTION_KEY was changed
        logger.warning("Pairing code not readable: channel=%s error=%s", channel["id"], type(exc).__name__)
        return "", ""


async def state(channel: dict[str, Any]) -> dict[str, Any]:
    """What the app shows the owner of the bot, and only them."""
    code, until = await _open_code(channel)
    name = await channel_manager.telegram_bot_name(channel) if code and channel["channel_type"] == "telegram" else ""
    return {
        "needs_pairing": needs_pairing(channel),
        "pairing_code": code or None,
        "pairing_expires_at": until if code else None,
        "pairing_url": f"https://t.me/{name}?start={code}" if name else None,
    }


async def admit(
    channel: dict[str, Any], channel_type: str, text: str, event_payload: dict[str, Any], *, private: bool,
) -> bool:
    """Whether this message may go on. If not, its sender has been told what they need to know."""
    if not _is_personal(channel):
        return True
    if private and await _pair(channel, channel_type, text, event_payload):
        return False
    if may_write(channel, channel_type, event_payload):
        return True
    await _tell_stranger(channel, channel_type, event_payload)
    return False


async def _pair(channel: dict[str, Any], channel_type: str, text: str, event_payload: dict[str, Any]) -> bool:
    """Make the sender of the code that works now the owner. Every try counts for the rate limit."""
    sent, sender = _WITH_CODE[channel_type].fullmatch(text or ""), event_payload.get(_SENDER[channel_type])
    code = (await _open_code(channel))[0] if sent and sender else ""
    if not code:
        return False
    try:
        await queue_manager.ensure_within_limits(str(channel["id"]), channel_type, event_payload)
    except RateLimitExceededError:
        return False
    if not hmac.compare_digest(sent[1].encode(), code.encode()):
        return False
    if not await redis_manager.redis.delete(f"{CODE_PREFIX}{channel['id']}"):
        return False  # somebody else was faster
    stored = await trigger_channel_dal.get_channel(channel["id"])
    if not stored:
        return False
    await trigger_channel_dal.update_channel(
        channel["id"], {"config": {**(stored.get("config") or {}), SENDER_FIELD: sender}},
    )
    logger.info("Personal bot connected to its owner: channel=%s type=%s", channel["id"], channel_type)
    await _say(channel, channel_type, PAIRED, event_payload)
    return True


async def _tell_stranger(channel: dict[str, Any], channel_type: str, event_payload: dict[str, Any]) -> None:
    """Once per window, as ``rate_limit_notice``. Never raises."""
    try:
        subject = rate_limiter.limit_subject(channel_type, event_payload)
        if subject and await rate_limiter.claim_notice(str(channel["id"]), subject):
            await _say(channel, channel_type, NOT_YOURS, event_payload)
    except Exception as exc:
        logger.warning("Stranger not told: channel=%s error=%s", channel["id"], type(exc).__name__)


async def _say(channel: dict[str, Any], channel_type: str, text: str, event_payload: dict[str, Any]) -> None:
    key = channel_replier.extract_sender_key(channel_type, event_payload)
    await channel_replier.send_channel_message(channel, channel_type, key, text, event_payload)
