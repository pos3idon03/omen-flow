"""Sliding-window rate limiter backed by Redis sorted sets."""

import os
import time

from app.features.queue.redis_pool import redis_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

_RATE_LIMIT_PER_CHANNEL = int(os.environ.get("QUEUE_RATE_LIMIT_PER_CHANNEL", "20"))
_RATE_LIMIT_WINDOW = int(os.environ.get("QUEUE_RATE_LIMIT_WINDOW_SECONDS", "60"))
_KEY_PREFIX = "rl:channel:"


async def check_rate_limit(channel_id: str) -> bool:
    """Return ``True`` if the request is allowed, ``False`` if rate-limited.

    Uses a Redis sorted-set sliding window: each accepted request is stored
    as a member scored by its timestamp.  Expired entries are pruned on every
    call so the set stays bounded.
    """
    redis = redis_manager.redis
    key = f"{_KEY_PREFIX}{channel_id}"
    now = time.time()
    window_start = now - _RATE_LIMIT_WINDOW

    pipe = redis.pipeline(transaction=True)
    pipe.zremrangebyscore(key, "-inf", window_start)
    pipe.zcard(key)
    results = await pipe.execute()
    current_count: int = results[1]

    if current_count >= _RATE_LIMIT_PER_CHANNEL:
        logger.warning(
            "Rate limit exceeded for channel %s (%d/%d in %ds window)",
            channel_id, current_count, _RATE_LIMIT_PER_CHANNEL, _RATE_LIMIT_WINDOW,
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
