"""Collapse duplicate deliveries of one inbound event.

Uses the shared Redis connection with ``SET NX`` and an expiry. Redis errors
are not caught here: the caller decides (the Slack route answers 503 so that
Slack retries).
"""

from app.features.queue.redis_pool import redis_manager

_PREFIX = "event_dedup:"


async def claim(key: str, ttl_seconds: int = 3600) -> bool:
    """True when this call is the first for ``key`` within ``ttl_seconds``."""
    stored = await redis_manager.redis.set(_PREFIX + key, "1", nx=True, ex=ttl_seconds)
    return bool(stored)


async def is_handled(key: str, claim_seconds: int) -> bool:
    """Whether the first call has done its work and extended ``key``, which it had claimed for ``claim_seconds``.

    Until then it may be at work, or have failed while Redis was away, so that the key was not released.
    """
    return await redis_manager.redis.ttl(_PREFIX + key) > claim_seconds


async def extend(key: str, ttl_seconds: int) -> None:
    """Keep a claimed ``key`` for ``ttl_seconds`` more (after the event was queued)."""
    await redis_manager.redis.expire(_PREFIX + key, ttl_seconds)


async def release(key: str) -> None:
    """Forget ``key`` so a retry of the event is accepted again."""
    await redis_manager.redis.delete(_PREFIX + key)
