"""Post-scratchpad context pruning for document reading tool results.

Replaces raw ``read_document_pages`` ToolMessage content with a compact
stub once the agent has summarised the chunk via ``write_scratchpad``.
This keeps the LLM context bounded across ReAct-loop iterations instead
of letting every raw page dump accumulate indefinitely.

The approach mirrors :func:`browser_result_compressor.dedup_snapshot_messages`
which does the same for Playwright browser snapshots.
"""

from __future__ import annotations

import re
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

_READ_TOOL = "read_document_pages"
_WRITE_TOOL = "write_scratchpad"
_KEEP_RECENT_READS = 1

_PAGINATION_RE = re.compile(
    r"\[Showing pages (\d+)-(\d+) of (\d+)\.",
)

_SCRATCHPAD_FALLBACK_STUB = (
    "[Pages summarized to scratchpad — use read_scratchpad to review "
    "findings, or re-read specific pages with read_document_pages if "
    "you need more detail.]"
)

_OVERFLOW_FALLBACK_STUB = (
    "[Pages were read but NOT saved to scratchpad — content was DISCARDED "
    "to save context space. You MUST call write_scratchpad with your "
    "findings after EVERY read_document_pages call. Use read_scratchpad "
    "to review what you have so far, or re-read these pages with "
    "read_document_pages(start_page=N).]"
)


def _build_page_stub(content: str, *, overflow: bool = False) -> str:
    """Build a stub that references the exact page range that was pruned.

    Parses the ``[Showing pages X-Y of Z. ...]`` footer that
    ``read_document_pages`` appends to every response.  Falls back to a
    generic stub when the footer is missing or unparseable.

    When *overflow* is True the stub warns the agent that the content was
    discarded (not saved to scratchpad) and urges it to use
    ``write_scratchpad`` going forward.
    """
    match = _PAGINATION_RE.search(content)
    if not match:
        return _OVERFLOW_FALLBACK_STUB if overflow else _SCRATCHPAD_FALLBACK_STUB
    start, end, total = match.group(1), match.group(2), match.group(3)
    if overflow:
        return (
            f"[Pages {start}-{end} (of {total}) were read but NOT saved to "
            f"scratchpad — content was DISCARDED to save context space. "
            f"WARNING: You are losing information! You MUST call "
            f"write_scratchpad after EVERY read_document_pages call. "
            f"To recover this data, call read_document_pages(start_page="
            f"{start}).]"
        )
    return (
        f"[Pages {start}-{end} (of {total}) summarized to scratchpad. "
        f"Use read_scratchpad to review findings. To retrieve full detail "
        f"for specific pages, call read_document_pages(start_page=N).]"
    )


def prune_document_page_messages(
    messages: list[Any],
    *,
    keep_recent: int = _KEEP_RECENT_READS,
) -> list[Any]:
    """Replace old ``read_document_pages`` results with a tiny stub.

    Two pruning strategies are combined:

    1. **Scratchpad-based**: any ``read_document_pages`` result followed by a
       ``write_scratchpad`` call is always pruned (the agent already persisted
       the key findings).
    2. **Overflow-based**: when the agent accumulates more than
       *keep_recent* un-summarised ``read_document_pages`` results, the
       oldest ones are pruned even without a scratchpad write.  This
       prevents unbounded context growth when the LLM skips the scratchpad.

    The stub includes the exact page range so the agent can re-read
    specific pages with ``read_document_pages(start_page=N)`` when needed.

    ``AIMessage.tool_calls`` entries are preserved intact (args are tiny)
    so the LLM continues to see correct calling patterns.

    When no document tools are present the list is returned unchanged
    (cheap identity check).
    """
    from langchain_core.messages import AIMessage, ToolMessage

    if not messages:
        return messages

    scratchpad_indices: list[int] = []
    read_entries: list[tuple[int, str]] = []

    for idx, msg in enumerate(messages):
        if not isinstance(msg, ToolMessage):
            continue
        name = getattr(msg, "name", None)
        if name == _WRITE_TOOL:
            scratchpad_indices.append(idx)
        elif name == _READ_TOOL:
            tid = getattr(msg, "tool_call_id", None)
            if tid:
                read_entries.append((idx, tid))

    if not read_entries:
        return messages

    scratchpad_prune_ids: set[str] = set()
    overflow_prune_ids: set[str] = set()

    # Strategy 1: prune reads that have a later scratchpad write
    for read_idx, tid in read_entries:
        if any(sp_idx > read_idx for sp_idx in scratchpad_indices):
            scratchpad_prune_ids.add(tid)

    # Strategy 2: prune excess reads even without scratchpad writes
    unsummarised = [
        (idx, tid)
        for idx, tid in read_entries
        if tid not in scratchpad_prune_ids
    ]
    if len(unsummarised) > keep_recent:
        overflow = unsummarised[: len(unsummarised) - keep_recent]
        for _, tid in overflow:
            overflow_prune_ids.add(tid)

    all_prune_ids = scratchpad_prune_ids | overflow_prune_ids
    if not all_prune_ids:
        return messages

    result: list[Any] = []
    for msg in messages:
        if isinstance(msg, ToolMessage):
            tid = getattr(msg, "tool_call_id", None)
            if tid in all_prune_ids:
                original_content = getattr(msg, "content", "") or ""
                is_overflow = tid in overflow_prune_ids
                result.append(ToolMessage(
                    content=_build_page_stub(
                        original_content, overflow=is_overflow,
                    ),
                    tool_call_id=msg.tool_call_id,
                    name=msg.name,
                ))
                continue

        result.append(msg)

    logger.debug(
        "Document context pruner: replaced %d read_document_pages result(s) "
        "(%d scratchpad-based, %d overflow-based)",
        len(all_prune_ids),
        len(scratchpad_prune_ids),
        len(overflow_prune_ids),
    )
    return result


_SCRATCHPAD_NUDGE = (
    "[SYSTEM REMINDER] You called read_document_pages but did NOT call "
    "write_scratchpad afterwards. The page content you just read will be "
    "DISCARDED from context on the next round. You MUST call "
    "write_scratchpad NOW to save your findings before they are lost. "
    "Follow this pattern every time: read_document_pages → write_scratchpad."
)


def build_scratchpad_nudge(
    messages: list[Any],
    tool_map: dict[str, Any],
) -> Any | None:
    """Return a nudge message if the agent read pages without writing to scratchpad.

    Scans backwards from the end of *messages* to find the most recent
    tool-call round.  If that round includes ``read_document_pages`` but
    no ``write_scratchpad``, returns a ``HumanMessage`` reminder that
    should be appended to the LLM's input.  Returns ``None`` otherwise.
    """
    if _READ_TOOL not in tool_map or _WRITE_TOOL not in tool_map:
        return None

    from langchain_core.messages import HumanMessage, ToolMessage

    has_recent_read = False
    has_recent_write = False
    for msg in reversed(messages):
        if not isinstance(msg, ToolMessage):
            break
        name = getattr(msg, "name", None)
        if name == _READ_TOOL:
            has_recent_read = True
        elif name == _WRITE_TOOL:
            has_recent_write = True

    if has_recent_read and not has_recent_write:
        return HumanMessage(content=_SCRATCHPAD_NUDGE)
    return None
