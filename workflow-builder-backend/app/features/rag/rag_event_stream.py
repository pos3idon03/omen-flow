"""Redis Streams event bus for RAG extraction progress.

Each RAG extraction publishes progress events to a Redis Stream keyed by
``rag:{store_id}``.  The API server subscribes to the stream and forwards
events to the browser via SSE.  Because events are persisted in Redis,
clients can reconnect after a page refresh and replay from where they
left off using ``last_event_id``.
"""

from __future__ import annotations

import json
import time
from typing import Any, AsyncIterator

from app.features.queue.redis_pool import redis_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

STREAM_PREFIX = "rag:"
CANCEL_PREFIX = "rag_cancel:"
STREAM_TTL_SECONDS = 7200
TERMINAL_STAGES = frozenset({"completed", "error", "cancelled"})
KEEPALIVE_EVENT_TYPE = "__keepalive__"


def _stream_key(store_id: str) -> str:
    return f"{STREAM_PREFIX}{store_id}"


def _cancel_key(store_id: str) -> str:
    return f"{CANCEL_PREFIX}{store_id}"


async def publish_event(store_id: str, event: dict[str, Any]) -> str:
    """Append *event* to the store's Redis Stream. Returns the stream entry ID."""
    redis = redis_manager.redis
    key = _stream_key(store_id)
    if "timestamp" not in event:
        event["timestamp"] = time.time()
    payload = json.dumps(event, default=str)
    entry_id: str = await redis.xadd(key, {"data": payload})
    stage = event.get("stage", "")
    if stage in TERMINAL_STAGES:
        await redis.expire(key, STREAM_TTL_SECONDS)
    return entry_id


async def subscribe_events(
    store_id: str,
    last_event_id: str = "0",
    *,
    block_ms: int = 15_000,
    max_idle_cycles: int = 200,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Yield ``(stream_id, event_dict)`` from the store's extraction stream.

    Starts reading after *last_event_id* (``"0"`` = from beginning).
    Stops when a terminal event is encountered or after *max_idle_cycles*
    of no data.
    """
    redis = redis_manager.redis
    key = _stream_key(store_id)
    cursor = last_event_id
    idle_cycles = 0

    while idle_cycles < max_idle_cycles:
        results = await redis.xread({key: cursor}, block=block_ms, count=50)
        if not results:
            idle_cycles += 1
            yield ("", {"type": KEEPALIVE_EVENT_TYPE})
            continue
        idle_cycles = 0
        for _stream_name, entries in results:
            for entry_id, fields in entries:
                cursor = entry_id
                raw = fields.get("data", "{}")
                try:
                    event = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    event = {"type": "unknown", "raw": raw}
                yield entry_id, event
                if event.get("stage") in TERMINAL_STAGES:
                    return


async def get_extraction_progress(store_id: str) -> dict[str, Any] | None:
    """Peek at the last event in the stream to get current progress."""
    redis = redis_manager.redis
    key = _stream_key(store_id)
    entries = await redis.xrevrange(key, count=1)
    if not entries:
        return None
    entry_id, fields = entries[0]
    raw = fields.get("data", "{}")
    try:
        event = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        event = {}
    return {"store_id": store_id, "last_event_id": entry_id, "last_event": event}


async def request_cancellation(store_id: str) -> None:
    """Signal the worker to cancel a RAG extraction."""
    redis = redis_manager.redis
    await redis.set(_cancel_key(store_id), "1", ex=STREAM_TTL_SECONDS)


async def is_cancellation_requested(store_id: str) -> bool:
    """Check if cancellation has been requested for a store extraction."""
    redis = redis_manager.redis
    return await redis.exists(_cancel_key(store_id)) > 0


async def clear_cancellation(store_id: str) -> None:
    """Clean up the cancel flag after processing."""
    redis = redis_manager.redis
    await redis.delete(_cancel_key(store_id))


async def clear_stream(store_id: str) -> None:
    """Delete the progress stream for a store (e.g. before re-extraction)."""
    redis = redis_manager.redis
    await redis.delete(_stream_key(store_id))
