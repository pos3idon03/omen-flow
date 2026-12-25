"""Loaded tools stay in the memory of this process: asking each server again took seconds before every message.

A copy serves everybody, so only ``may_be_kept`` tools come here, and they are loaded for nobody. It counts only for the
saved row that it was loaded from. When it is old it still answers, and a new one is loaded meanwhile. Kept tools are never
changed after loading: whoever needs another one makes a copy.
"""

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from contextvars import Context
from dataclasses import dataclass, field
from time import monotonic
from typing import Any

from app.features.tools.connection import signs_in_per_person
from app.utils.logger import get_logger

logger = get_logger(__name__)

KEEP_SECONDS = 3600
RETRY_SECONDS = 300  # after a new copy could not be loaded
UNUSED_SECONDS = 2 * KEEP_SECONDS  # then a copy goes, as it holds the key of a tool that may be deleted
_MOST = 200  # copies

# Its tools hold the sandboxes of conversations, and those without a thread would meet in one. It loads at once anyway.
WITH_A_STATE = frozenset({"sandbox_toolkit"})

Load = Callable[[], Awaitable[Any]]


class SavedTool(dict[str, Any]):
    """A row of the table of tools. A type, as whatever is written into an agent or a workflow could name any mark itself."""


@dataclass
class _Copy:
    row: str  # a digest, as the row has secrets
    tool: Any = field(repr=False)
    fresh_until: float
    going: asyncio.TimerHandle | None = field(default=None, repr=False)


@dataclass
class _Loading:
    task: asyncio.Task
    waiting: int = 0


_kept: dict[str, _Copy] = {}
_loading: dict[tuple[str, str], _Loading] = {}
_refreshing: dict[str, asyncio.Task] = {}  # also the reference that keeps each task alive


def may_be_kept(cfg: dict[str, Any]) -> bool:
    return isinstance(cfg, SavedTool) and not signs_in_per_person(cfg) and cfg.get("source_tool") not in WITH_A_STATE


async def get(cfg: dict[str, Any], load: Load) -> tuple[Any, bool]:
    """The tool of this row, and whether it came from memory. What ``load`` raises is raised, and no failure is kept."""
    tool_id = str(cfg["id"])
    row = hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()
    copy = _kept.get(tool_id)
    if copy is None or copy.row != row:
        _drop(tool_id)
        return await _load_together(tool_id, row, load), False
    _used(tool_id, copy)
    if monotonic() >= copy.fresh_until and tool_id not in _refreshing:
        # In no context: it is not the work of the run that happens to ask.
        _refreshing[tool_id] = task = asyncio.create_task(_refresh(tool_id, copy, load), context=Context())
        task.add_done_callback(lambda _: _refreshing.pop(tool_id, None))
    return copy.tool, True


def _used(tool_id: str, copy: _Copy) -> None:
    """Let this copy go later, also when nobody asks for any tool until then."""
    if copy.going:
        copy.going.cancel()
    copy.going = asyncio.get_running_loop().call_later(UNUSED_SECONDS, _drop, tool_id)


def _drop(tool_id: str) -> None:
    copy = _kept.pop(tool_id, None)
    if copy and copy.going:
        copy.going.cancel()


async def _load_together(tool_id: str, row: str, load: Load) -> Any:
    """Who asks meanwhile waits for the same load. It ends early only when nobody waits any more."""
    key = (tool_id, row)
    if key not in _loading:
        _loading[key] = _Loading(asyncio.create_task(_load_and_keep(tool_id, row, load), context=Context()))
    loading = _loading[key]
    loading.waiting += 1
    try:
        return await asyncio.shield(loading.task)
    finally:
        loading.waiting -= 1
        if not loading.waiting:
            _loading.pop(key, None)  # first, so that nobody joins what is being cancelled
            loading.task.cancel()
            await asyncio.wait({loading.task})


async def _load_and_keep(tool_id: str, row: str, load: Load) -> Any:
    tool = await load()
    if tool:
        _drop(tool_id)
        while len(_kept) >= _MOST:
            _drop(next(iter(_kept)))
        _kept[tool_id] = copy = _Copy(row, tool, monotonic() + KEEP_SECONDS)
        _used(tool_id, copy)
    return tool


async def _refresh(tool_id: str, copy: _Copy, load: Load) -> None:
    tool, why = None, "nothing came"
    try:
        tool = await load()
    except Exception as exc:
        why = type(exc).__name__
    if tool:
        copy.tool = tool
    else:
        logger.warning("Tool %s was not loaded again, its old copy stays: %s", tool_id, why)
    copy.fresh_until = monotonic() + (KEEP_SECONDS if tool else RETRY_SECONDS)


async def stop() -> None:
    """End the loading in the background."""
    tasks = list(_refreshing.values())
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
