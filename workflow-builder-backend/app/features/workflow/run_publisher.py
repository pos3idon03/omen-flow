"""Telling an event of a run: to whoever reads its stream, and the last one first to the conversation that keeps it."""

import asyncio
from typing import Any

from app.features.workflow import chat_turns
from app.features.workflow.run_event_stream import (
    PLANS_TTL_SECONDS,
    RUN_TTL_SECONDS,
    TERMINAL_EVENT_TYPES,
    append_event,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Seconds between the tries to write to Redis. One that stored the event but could not say so leaves it there twice.
WAITS = (0.2, 1)
WAITS_FOR_THE_LAST = (0.2, 1, 3, 10, 30)


async def publish_event(run_id: str, event: dict[str, Any]) -> str:
    """Append *event* to the run's stream. Returns the stream entry ID, or "" when Redis did not take it.

    Before the last event the result is in the conversation of the run, if it has one. When it
    could not be written there, the events stay until somebody reads it (``chat_turns.settled``).
    A failure of Redis ends no run: only for ``execution_paused``, which a plan goes on from, it is raised.
    """
    kind = event.get("type", "")
    expires_in, waits = None, WAITS
    if kind in TERMINAL_EVENT_TYPES:
        event, is_kept = await chat_turns.save_result(run_id, event)
        expires_in, waits = RUN_TTL_SECONDS if is_kept else PLANS_TTL_SECONDS, WAITS_FOR_THE_LAST
    elif kind == "execution_paused":  # maybe the user never answers. For a reviewer it stays: see is_wanted
        expires_in = PLANS_TTL_SECONDS
    for wait in (*waits, None):
        try:
            return await append_event(run_id, event, expires_in)
        except Exception as exc:
            logger.warning("Event not written: run=%s type=%s error=%s", run_id, kind, type(exc).__name__)
            if wait is None and kind == "execution_paused":
                raise
        if wait is not None:
            await asyncio.sleep(wait)
    logger.error("Event given up: run=%s type=%s", run_id, kind)
    return ""
