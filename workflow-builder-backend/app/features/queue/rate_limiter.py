"""Sliding-window rate limiter backed by Redis sorted sets."""

import os
import time

from app.features.queue.redis_pool import redis_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

_RATE_LIMIT_PER_CHANNEL = int(os.environ.get("QUEUE_RATE_LIMIT_PER_CHANNEL", "20"))
_RATE_LIMIT_WINDOW = int(os.environ.get("QUEUE_RATE_LIMIT_WINDOW_SECONDS", "60"))
_RATE_LIMIT_PER_SENDER = int(os.environ.get("QUEUE_RATE_LIMIT_PER_SENDER", "8"))
_KEY_PREFIX = "rl:channel:"
_SENDER_PREFIX = "rl:sender:"
_NOTICE_PREFIX = "rl:notice:"


def limit_subject(channel_type: str, event_payload: dict) -> str:
    """Who a message counts against: the Telegram chat or the Slack user (any thread)."""
    field = {"telegram": "chat_id", "slack": "slack_user_id"}.get(channel_type)
    return str(event_payload.get(field) or "") if field else ""


async def check_sender_limit(channel_id: str, subject: str) -> bool:
    """Like ``check_rate_limit`` but for one sender on one channel."""
    return await _allow(
        f"{_SENDER_PREFIX}{channel_id}:{subject}", _RATE_LIMIT_PER_SENDER, f"{channel_id} (sender)",
    )


async def claim_notice(channel_id: str, subject: str) -> bool:
    """True once per sender per window: the right to tell them they are too fast."""
    key = f"{_NOTICE_PREFIX}{channel_id}:{subject}"
    return bool(await redis_manager.redis.set(key, "1", nx=True, ex=_RATE_LIMIT_WINDOW))


async def check_rate_limit(channel_id: str) -> bool:
    """Return ``True`` if the request is allowed, ``False`` if rate-limited.

    Uses a Redis sorted-set sliding window: each accepted request is stored
    as a member scored by its timestamp.  Expired entries are pruned on every
    call so the set stays bounded.
    """
    return await _allow(f"{_KEY_PREFIX}{channel_id}", _RATE_LIMIT_PER_CHANNEL, channel_id)


async def _allow(key: str, limit: int, label: str = "") -> bool:
    redis = redis_manager.redis
    now = time.time()
    window_start = now - _RATE_LIMIT_WINDOW

    pipe = redis.pipeline(transaction=True)
    pipe.zremrangebyscore(key, "-inf", window_start)
    pipe.zcard(key)
    results = await pipe.execute()
    current_count: int = results[1]

    if current_count >= limit:
        logger.warning(
            "Rate limit exceeded for channel %s (%d/%d in %ds window)",
            label or key, current_count, limit, _RATE_LIMIT_WINDOW,
        )
        return False

    await redis.zadd(key, {f"{now}": now})
    await redis.expire(key, _RATE_LIMIT_WINDOW + 10)
    return True


async def get_channel_usage(channel_id: str) -> dict:
    """Return current usage stats for a channel (for monitoring)."""
    redis = redis_manager.redis
    key = f"{_KEY_PREFIX}{channel_id}"
    now = time.time()
    window_start = now - _RATE_LIMIT_WINDOW

    await redis.zremrangebyscore(key, "-inf", window_start)
    count = await redis.zcard(key)
    return {
        "channel_id": channel_id,
        "current": count,
        "limit": _RATE_LIMIT_PER_CHANNEL,
        "window_seconds": _RATE_LIMIT_WINDOW,
    }
