"""Backpressure check: reject new triggers when the queue is too deep."""

import os

from app.features.queue.redis_pool import redis_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

_BACKPRESSURE_THRESHOLD = int(os.environ.get("QUEUE_BACKPRESSURE_THRESHOLD", "100"))

_ARQ_QUEUE_KEY = "arq:queue"


async def is_overloaded() -> bool:
    """Return ``True`` when the pending job count exceeds the threshold."""
    depth = await get_queue_depth()
    if depth >= _BACKPRESSURE_THRESHOLD:
        logger.warning(
            "Backpressure triggered: queue depth %d >= threshold %d",
            depth, _BACKPRESSURE_THRESHOLD,
        )
        return True
    return False


async def get_queue_depth() -> int:
    """Return the number of pending jobs in the arq queue."""
    redis = redis_manager.redis
    return await redis.zcard(_ARQ_QUEUE_KEY)


async def get_backpressure_stats() -> dict:
    """Return current queue depth and threshold (for monitoring)."""
    depth = await get_queue_depth()
    return {
        "queue_depth": depth,
        "threshold": _BACKPRESSURE_THRESHOLD,
        "is_overloaded": depth >= _BACKPRESSURE_THRESHOLD,
    }
