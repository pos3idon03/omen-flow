"""Redis Streams event bus for durable workflow runs.

Each workflow run publishes SSE-shaped events to a Redis Stream keyed by
``run:{run_id}``.  The API server subscribes to the stream and forwards
events to the browser via SSE.  Because events are persisted in Redis,
clients can reconnect after a page refresh and replay from where they
left off using ``last_event_id``.
"""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

from app.features.queue.redis_pool import redis_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

STREAM_PREFIX = "run:"
CANCEL_PREFIX = "run_cancel:"
RUN_TTL_SECONDS = 3600
TERMINAL_EVENT_TYPES = frozenset({"done", "interrupted", "interrupt", "terminated", "error"})
KEEPALIVE_EVENT_TYPE = "__keepalive__"


def _stream_key(run_id: str) -> str:
    return f"{STREAM_PREFIX}{run_id}"


def _cancel_key(run_id: str) -> str:
    return f"{CANCEL_PREFIX}{run_id}"


async def publish_event(run_id: str, event: dict[str, Any]) -> str:
    """Append *event* to the run's Redis Stream. Returns the stream entry ID."""
    redis = redis_manager.redis
    key = _stream_key(run_id)
    payload = json.dumps(event, default=str)
    entry_id: str = await redis.xadd(key, {"data": payload})
    event_type = event.get("type", "")
    if event_type in TERMINAL_EVENT_TYPES:
        await redis.expire(key, RUN_TTL_SECONDS)
    return entry_id


async def subscribe_events(
    run_id: str,
    last_event_id: str = "0",
    *,
    block_ms: int = 15_000,
    max_idle_cycles: int = 200,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Yield ``(stream_id, event_dict)`` from the run's stream.

    Starts reading after *last_event_id* (``"0"`` = from beginning).
    Stops when a terminal event is encountered or after *max_idle_cycles*
    of no data (i.e. ``block_ms * max_idle_cycles`` total wait).

    Yields keepalive sentinel events on idle cycles so that the SSE
    transport layer can emit comments that keep reverse-proxy connections
    (e.g. nginx ``proxy_read_timeout``) alive during long-running
    workflow operations.
    """
    redis = redis_manager.redis
    key = _stream_key(run_id)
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
                if event.get("type") in TERMINAL_EVENT_TYPES:
                    return


async def get_run_status(run_id: str) -> dict[str, Any] | None:
    """Peek at the last event in the run's stream to determine status."""
    redis = redis_manager.redis
    key = _stream_key(run_id)
    entries = await redis.xrevrange(key, count=1)
    if not entries:
        return None
    entry_id, fields = entries[0]
    raw = fields.get("data", "{}")
    try:
        event = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        event = {}
    event_type = event.get("type", "running")
    if event_type in TERMINAL_EVENT_TYPES:
        status = "done" if event_type == "done" else event_type
    else:
        status = "running"
    return {"run_id": run_id, "status": status, "last_event_id": entry_id, "last_event": event}


async def set_run_ttl(run_id: str, seconds: int = RUN_TTL_SECONDS) -> None:
    """Set TTL on the run stream so it auto-expires after completion."""
    redis = redis_manager.redis
    await redis.expire(_stream_key(run_id), seconds)


async def request_cancellation(run_id: str) -> None:
    """Signal the worker to cancel a run."""
    redis = redis_manager.redis
    await redis.set(_cancel_key(run_id), "1", ex=RUN_TTL_SECONDS)


async def is_cancellation_requested(run_id: str) -> bool:
    """Check if cancellation has been requested for a run."""
    redis = redis_manager.redis
    return await redis.exists(_cancel_key(run_id)) > 0


async def clear_cancellation(run_id: str) -> None:
    """Clean up the cancel flag after processing."""
    redis = redis_manager.redis
    await redis.delete(_cancel_key(run_id))
