"""In-process memory of successful tool invocations for few-shot injection.

Records the *last* successful parameter set per (agent, tool) pair so that
retry attempts and re-dispatched agents receive a concrete example of how
to call each tool correctly.  Arguments hold what a person asked for and the
names of their files, and an agent works for many people, so each conversation
has examples of its own.  Only the most recent success of each tool is kept,
and only for the conversations of late.

The store is intentionally in-process (not persisted) — it resets on deploy
and only helps within the lifetime of a single worker.  A persistence layer
can be added later without changing the public API.
"""

from __future__ import annotations

import threading
from typing import Any

from app.utils.logger import get_logger
from app.utils.run_thread import current_thread

logger = get_logger(__name__)

_MAX_ARG_CHARS = 500
_MAX_EXAMPLES_PER_PROMPT = 3
_MAX_KEPT = 2000

_lock = threading.Lock()
_store: dict[tuple[str, str, str], dict[str, Any]] = {}  # by conversation, agent and tool


def record_success(
    node_name: str,
    tool_name: str,
    tool_args: dict[str, Any],
) -> None:
    """Record a successful tool invocation for future few-shot reference."""
    trimmed = {
        k: str(v)[:_MAX_ARG_CHARS] for k, v in tool_args.items()
    }
    key = (current_thread(), node_name, tool_name)
    with _lock:
        _store.pop(key, None)  # so that it counts as the newest
        _store[key] = trimmed
        while len(_store) > _MAX_KEPT:
            del _store[next(iter(_store))]


def get_examples(
    node_name: str,
    tool_names: list[str],
    max_examples: int = _MAX_EXAMPLES_PER_PROMPT,
) -> list[dict[str, Any]]:
    """Return up to *max_examples* successful invocation records for the agent.

    Each entry is ``{"tool_name": ..., "args": {...}}``.
    """
    results: list[dict[str, Any]] = []
    thread = current_thread()
    with _lock:
        for tname in tool_names:
            args = _store.get((thread, node_name, tname))
            if args is not None:
                results.append({"tool_name": tname, "args": dict(args)})
            if len(results) >= max_examples:
                break
    return results


def format_few_shot_block(
    node_name: str,
    tool_names: list[str],
) -> str:
    """Build a prompt block with prior successful tool call examples.

    Returns an empty string when no relevant history exists.
    """
    examples = get_examples(node_name, tool_names)
    if not examples:
        return ""

    lines = ["[Prior Successful Tool Calls — use these as reference for parameter formats]"]
    for ex in examples:
        args_str = ", ".join(f'{k}="{v}"' for k, v in ex["args"].items())
        lines.append(f"  {ex['tool_name']}({args_str})")
    return "\n".join(lines)


def clear(node_name: str | None = None) -> None:
    """Clear stored examples.  If *node_name* is given, only that agent's entries."""
    with _lock:
        if node_name is None:
            _store.clear()
        else:
            keys = [k for k in _store if k[1] == node_name]
            for k in keys:
                del _store[k]
