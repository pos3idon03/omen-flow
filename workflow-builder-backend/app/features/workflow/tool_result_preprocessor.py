"""Pre-process large tool results before they reach the deepagents SDK.

The deepagents ``FilesystemMiddleware`` evicts tool results exceeding
~80 000 chars (20 000 tokens) into a virtual file and gives the LLM a
tiny head/tail preview.  The model then enters a costly ``read_file``
pagination loop to reconstruct the content, often timing out.

This module intercepts tool results *before* the SDK sees them and
produces a compressed-but-lossless representation that stays under the
eviction threshold.  The **full** content is simultaneously written to
the agent's virtual filesystem so the model can still retrieve any
section with a single targeted ``read_file`` call.
"""

from __future__ import annotations

import re
import textwrap
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

COMPRESSION_CHAR_THRESHOLD: int = 60_000
"""Compress tool results whose text is longer than this (chars)."""

MAX_INLINE_CHARS: int = 70_000
"""Maximum chars to keep inline after compression.

Must stay below the SDK's eviction boundary
(``NUM_CHARS_PER_TOKEN * tool_token_limit_before_evict`` = 80 000).
"""

HEADING_PATTERN = re.compile(
    r"^(#{1,6})\s+(.+)",
    re.MULTILINE,
)

TOOLS_ELIGIBLE_FOR_COMPRESSION: frozenset[str] = frozenset({
    "markitdown_convert_to_markdown",
})

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def should_compress(tool_name: str, content: str) -> bool:
    """Return True when *content* is large enough to warrant compression."""
    return (
        tool_name in TOOLS_ELIGIBLE_FOR_COMPRESSION
        and len(content) > COMPRESSION_CHAR_THRESHOLD
    )


def compress_tool_result(
    content: str,
    *,
    tool_name: str,
    source_hint: str = "",
) -> tuple[str, str]:
    """Return ``(compressed, full_document_path)`` for a large tool result.

    Parameters
    ----------
    content:
        The raw (large) tool result text.
    tool_name:
        Name of the tool that produced the result.
    source_hint:
        Optional original filename or URI to derive the storage path.

    Returns
    -------
    compressed:
        A self-contained text block that fits under *MAX_INLINE_CHARS*.
        Contains metadata, a generated table of contents, and as much of
        the body as possible.
    full_document_path:
        The virtual-filesystem path where the full content should be
        stored (caller is responsible for the actual write).
    """
    lines = content.splitlines()
    total_lines = len(lines)
    total_chars = len(content)

    doc_path = _derive_document_path(source_hint, tool_name)
    toc = _build_table_of_contents(lines)

    header = _build_metadata_header(
        total_lines=total_lines,
        total_chars=total_chars,
        source=source_hint,
        doc_path=doc_path,
    )

    toc_section = ""
    if toc:
        toc_section = "\n\n## Document Structure (Table of Contents)\n" + toc

    budget = MAX_INLINE_CHARS - len(header) - len(toc_section) - 500
    body = _extract_body(lines, budget)

    compressed = header + toc_section + "\n\n## Document Content\n" + body

    if len(compressed) > MAX_INLINE_CHARS:
        compressed = compressed[:MAX_INLINE_CHARS]

    logger.info(
        "Compressed tool result for '%s': %d -> %d chars (%.0f%% reduction). "
        "Full document stored at %s",
        tool_name,
        total_chars,
        len(compressed),
        (1 - len(compressed) / total_chars) * 100,
        doc_path,
    )
    return compressed, doc_path


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _derive_document_path(source_hint: str, tool_name: str) -> str:
    """Build a virtual-filesystem path from the source filename or tool name."""
    name = "document"
    if source_hint:
        clean = source_hint.split("/")[-1]
        clean = re.sub(r"^file:///workdir/", "", clean)
        clean = re.sub(r"\.[^.]+$", "", clean)
        if clean:
            name = re.sub(r"[^\w\-.]", "_", clean)

    return f"/workdir/documents/{name}.md"


def _build_metadata_header(
    *,
    total_lines: int,
    total_chars: int,
    source: str,
    doc_path: str,
) -> str:
    return textwrap.dedent(f"""\
        ## Document Metadata
        - **Source:** {source or 'N/A'}
        - **Total lines:** {total_lines:,}
        - **Total characters:** {total_chars:,}
        - **Full document path:** `{doc_path}`

        > **Tip:** The content below contains the document's structure and the main body.
        > If you need a section not shown here, use `read_file` with the path above
        > and a targeted `offset`/`limit` based on the line numbers in the table of contents.
        > Do NOT paginate through the entire document.""")


def _build_table_of_contents(lines: list[str]) -> str:
    """Extract markdown headings to build a navigable TOC with line numbers."""
    entries: list[str] = []
    for i, line in enumerate(lines, start=1):
        m = HEADING_PATTERN.match(line)
        if m:
            level = len(m.group(1))
            title = m.group(2).strip()
            indent = "  " * (level - 1)
            entries.append(f"{indent}- **Line {i}:** {title}")

    if not entries:
        return ""

    if len(entries) > 200:
        entries = entries[:200]
        entries.append("  - ... (truncated, more sections in full document)")

    return "\n".join(entries)


def _extract_body(lines: list[str], char_budget: int) -> str:
    """Extract as much of the document body as fits within *char_budget*.

    Prioritises the beginning of the document (which typically contains
    the most important overview/summary sections).  Appends a short
    tail sample when the full content doesn't fit.
    """
    full_text = "\n".join(lines)
    if len(full_text) <= char_budget:
        return full_text

    tail_budget = min(2000, char_budget // 10)
    head_budget = char_budget - tail_budget - 200

    head_part = full_text[:head_budget]
    last_newline = head_part.rfind("\n")
    if last_newline > head_budget * 0.8:
        head_part = head_part[:last_newline]

    tail_part = full_text[-tail_budget:]
    first_newline = tail_part.find("\n")
    if first_newline > 0:
        tail_part = tail_part[first_newline + 1:]

    omitted = len(full_text) - len(head_part) - len(tail_part)
    separator = (
        f"\n\n... [{omitted:,} characters omitted — use `read_file` on the "
        f"full document path with a targeted offset if you need this section] ...\n\n"
    )
    return head_part + separator + tail_part
