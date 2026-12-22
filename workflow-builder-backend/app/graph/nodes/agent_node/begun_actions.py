"""Which actions a turn has begun that goes on from the steps of an earlier one (``cut_off``), written down before each.

When the turn is stopped or its worker killed, the conversation keeps nothing of it. The next turn would then be told that
an open call was not run, although this one has made it.
"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from app.features.workflow import pause_gate
from app.utils.actions_begun import mark_action_begun
from app.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class _Turn:
    thread_id: str
    at: int  # how many messages the conversation has
    one_by_one: asyncio.Lock = field(default_factory=asyncio.Lock)  # tools of one reply work at the same time


_turn: ContextVar[_Turn | None] = ContextVar("turn_that_goes_on", default=None)


@contextmanager
def written_down(thread_id: str, at: int) -> Iterator[None]:
    token = _turn.set(_Turn(thread_id, at))
    try:
        yield
    finally:
        _turn.reset(token)


async def begin(tool_name: str) -> None:
    """Say it just before a tool works that may change something."""
    mark_action_begun(tool_name)
    if turn := _turn.get():
        await _write_down(turn, tool_name)


async def _write_down(turn: _Turn, tool_name: str) -> None:
    try:
        async with turn.one_by_one:
            await pause_gate.add_begun_action(turn.thread_id, turn.at, tool_name)
    except Exception as exc:  # the next turn is told to check first all the same
        logger.warning("Begun action not written down: thread=%s error=%s", turn.thread_id, type(exc).__name__)


async def of(thread_id: str) -> list[dict[str, Any]]:
    try:
        return await pause_gate.begun_actions(thread_id)
    except Exception as exc:
        logger.warning("Begun actions not found: thread=%s error=%s", thread_id, type(exc).__name__)
        return []
