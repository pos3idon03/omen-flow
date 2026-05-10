"""Post-processing for Playwright browser tool results.

Compresses accessibility-tree snapshots returned by Playwright MCP so they
fit comfortably in the LLM context window without losing actionable
information (interactive elements, selected values, page structure).
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from app.utils.logger import get_logger

logger = get_logger(__name__)

_SNAPSHOT_STUB = "[Snapshot superseded — see latest snapshot below]"
_SNAPSHOT_TOOL_NAMES = frozenset({
    "playwright_browser_snapshot",
    "playwright_browser_take_screenshot",
})

_MAX_OPTIONS_SHOWN = 5
_SNAPSHOT_MARKER = "### Snapshot"

_OPTION_RE = re.compile(r"^(\s*)-\s*option\s+\"(.*)\"(.*)$")
_IMG_RE = re.compile(r"^(\s*)-?\s*img\s+\"(.+?)\"")
_NODE_TYPE_RE = re.compile(r"^(\s*)-\s*(\w+)(?:\s|$)")

_INTERACTIVE_TYPES = frozenset({
    "link", "button", "textbox", "combobox", "checkbox",
    "heading", "navigation", "option", "tab", "tabpanel",
    "dialog", "alertdialog", "menuitem", "radio", "slider",
    "switch", "progressbar", "status", "alert", "listitem",
})

_CONTAINER_TYPES = frozenset({
    "generic", "section", "main", "article", "group",
    "list", "region", "banner", "contentinfo", "complementary",
    "form", "search",
})


def compress_playwright_result(content: str) -> str:
    """Compress a Playwright tool result by reducing snapshot noise.

    Applies three transforms to the YAML accessibility-tree snapshot:
    1. Collapses long ``option`` lists (e.g. country dropdowns) to
       the first few entries plus a count, preserving ``[selected]``.
    2. Deduplicates repeated ``img`` blocks with identical alt text
       (common in auto-scrolling logo marquees).
    3. Prunes non-interactive container nodes that add no actionable
       information for the LLM.

    Non-snapshot content passes through unchanged.
    """
    if _SNAPSHOT_MARKER not in content:
        return content

    parts = content.split(_SNAPSHOT_MARKER, 1)
    if len(parts) < 2:
        return content

    header, snapshot = parts
    original_len = len(content)

    snapshot = _collapse_option_lists(snapshot)
    snapshot = _deduplicate_images(snapshot)
    snapshot = _prune_non_interactive_nodes(snapshot)

    result = header + _SNAPSHOT_MARKER + snapshot
    if len(result) < original_len:
        logger.debug(
            "Playwright snapshot compressed: %d -> %d chars (%.0f%% reduction)",
            original_len, len(result),
            (1 - len(result) / original_len) * 100,
        )
    return result


def _collapse_option_lists(snapshot: str) -> str:
    """Collapse consecutive ``option`` lines, keeping the first N and any selected."""
    lines = snapshot.split("\n")
    result: list[str] = []
    option_buffer: list[str] = []
    option_indent: str | None = None

    for line in lines:
        match = _OPTION_RE.match(line)
        if match:
            if option_indent is None:
                option_indent = match.group(1)
            option_buffer.append(line)
            continue

        if option_buffer:
            result.extend(_summarize_options(option_buffer, option_indent or ""))
            option_buffer = []
            option_indent = None

        result.append(line)

    if option_buffer:
        result.extend(_summarize_options(option_buffer, option_indent or ""))

    return "\n".join(result)


def _summarize_options(
    options: Sequence[str], indent: str,
) -> list[str]:
    """Keep first N options, the selected one, and a count of the rest."""
    if len(options) <= _MAX_OPTIONS_SHOWN + 1:
        return list(options)

    kept = list(options[:_MAX_OPTIONS_SHOWN])

    selected = [o for o in options if "[selected]" in o]
    selected_already_kept = any("[selected]" in k for k in kept)

    omitted = len(options) - _MAX_OPTIONS_SHOWN
    if selected and not selected_already_kept:
        kept.append(selected[0])
        omitted -= 1

    kept.append(f"{indent}- ... ({omitted} more options omitted)")
    return kept


def _deduplicate_images(snapshot: str) -> str:
    """Collapse runs of ``img`` elements that repeat the same alt text."""
    lines = snapshot.split("\n")
    result: list[str] = []
    img_buffer: list[str] = []
    seen_alts: dict[str, int] = {}

    for line in lines:
        match = _IMG_RE.match(line)
        if match:
            alt = match.group(2)
            seen_alts[alt] = seen_alts.get(alt, 0) + 1
            img_buffer.append(line)
            continue

        if img_buffer:
            result.extend(_flush_images(img_buffer, seen_alts))
            img_buffer = []
            seen_alts = {}

        result.append(line)

    if img_buffer:
        result.extend(_flush_images(img_buffer, seen_alts))

    return "\n".join(result)


def _flush_images(
    buffer: Sequence[str], seen_alts: dict[str, int],
) -> list[str]:
    """Emit unique images; if any were duplicated, add a note."""
    total_dupes = sum(v - 1 for v in seen_alts.values() if v > 1)
    if total_dupes == 0:
        return list(buffer)

    unique: list[str] = []
    emitted_alts: set[str] = set()
    for line in buffer:
        match = _IMG_RE.match(line)
        if match:
            alt = match.group(2)
            if alt in emitted_alts:
                continue
            emitted_alts.add(alt)
        unique.append(line)

    indent = ""
    if buffer:
        first_match = _IMG_RE.match(buffer[0])
        if first_match:
            indent = first_match.group(1)
    unique.append(f"{indent}  (... {total_dupes} duplicate images omitted)")
    return unique


# ---------------------------------------------------------------------------
# Accessibility tree pruning: drop non-interactive containers
# ---------------------------------------------------------------------------


def _prune_non_interactive_nodes(snapshot: str) -> str:
    """Remove non-interactive container nodes with no interactive descendants.

    Uses a two-pass approach over the YAML-like accessibility tree:
    1. Parse each line into (indent_level, node_type, line_text).
    2. Bottom-up pass: mark every line whose node_type is interactive, then
       propagate "keep" upward to ancestor containers.
    Emit only lines that are marked "keep" (or non-tree lines like code
    fences and plain text).
    """
    lines = snapshot.split("\n")
    parsed: list[tuple[int, str | None, str]] = []

    for line in lines:
        match = _NODE_TYPE_RE.match(line)
        if match:
            indent = len(match.group(1))
            node_type = match.group(2)
            parsed.append((indent, node_type, line))
        else:
            parsed.append((-1, None, line))

    n = len(parsed)
    keep = [False] * n

    for i, (indent, node_type, _line) in enumerate(parsed):
        if node_type is None:
            keep[i] = True
            continue
        if node_type in _INTERACTIVE_TYPES:
            keep[i] = True

    for i in range(n - 1, -1, -1):
        if not keep[i]:
            continue
        indent_i, node_type_i, _ = parsed[i]
        if node_type_i is None or indent_i < 0:
            continue
        for j in range(i - 1, -1, -1):
            indent_j, node_type_j, _ = parsed[j]
            if node_type_j is None:
                continue
            if indent_j < indent_i:
                keep[j] = True
                indent_i = indent_j
                if indent_j == 0:
                    break

    result = [line for kept, (_, _, line) in zip(keep, parsed) if kept]
    pruned = n - len(result)
    if pruned > 0:
        logger.debug("Accessibility tree pruned %d non-interactive lines", pruned)
    return "\n".join(result)


# ---------------------------------------------------------------------------
# Message-level deduplication: keep only the latest browser snapshot
# ---------------------------------------------------------------------------


def dedup_snapshot_messages(messages: list[Any]) -> list[Any]:
    """Replace all but the most recent Playwright snapshot with a tiny stub.

    Walks *messages* in reverse to find the latest ``ToolMessage`` whose
    ``.name`` is a known snapshot tool.  Every earlier snapshot
    ``ToolMessage`` is replaced with a short stub so token usage stays flat
    across ReAct loop iterations.

    The corresponding ``AIMessage`` tool-call arguments for superseded
    snapshots are also compacted so the call/response pair remains valid.
    """
    from langchain_core.messages import AIMessage, ToolMessage

    if not messages:
        return messages

    snapshot_ids: set[str] = set()
    latest_snapshot_id: str | None = None

    for msg in reversed(messages):
        if (
            isinstance(msg, ToolMessage)
            and getattr(msg, "name", None) in _SNAPSHOT_TOOL_NAMES
        ):
            tid = getattr(msg, "tool_call_id", None)
            if tid:
                if latest_snapshot_id is None:
                    latest_snapshot_id = tid
                else:
                    snapshot_ids.add(tid)

    if not snapshot_ids:
        return messages

    result: list[Any] = []
    for msg in messages:
        if isinstance(msg, ToolMessage):
            tid = getattr(msg, "tool_call_id", None)
            if tid in snapshot_ids:
                result.append(ToolMessage(
                    content=_SNAPSHOT_STUB,
                    tool_call_id=msg.tool_call_id,
                    name=msg.name,
                ))
                continue

        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            needs_compact = any(
                tc.get("id") in snapshot_ids for tc in msg.tool_calls
            )
            if needs_compact:
                new_calls = []
                for tc in msg.tool_calls:
                    if tc.get("id") in snapshot_ids:
                        new_calls.append({**tc, "args": {}})
                    else:
                        new_calls.append(tc)
                msg = AIMessage(
                    content=msg.content,
                    tool_calls=new_calls,
                    additional_kwargs=msg.additional_kwargs,
                )

        result.append(msg)

    replaced = len(snapshot_ids)
    logger.debug(
        "Snapshot dedup: replaced %d old snapshot(s), kept latest (id=%s)",
        replaced, latest_snapshot_id,
    )
    return result
