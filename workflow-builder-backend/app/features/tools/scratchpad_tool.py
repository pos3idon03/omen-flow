"""Scratchpad tools for iterative document reading.

The agent writes condensed findings to the scratchpad as it reads through
a document in chunks, preserving key information across context-window trims.
Scratchpads are keyed by ``thread_id`` and cleared when the run completes.
"""

from langchain_core.tools import tool

from app.utils.logger import get_logger

logger = get_logger(__name__)

_scratchpads: dict[str, str] = {}


def create_write_scratchpad_tool(thread_id: str):
    """Return a tool that appends content to the scratchpad for *thread_id*."""

    @tool
    def write_scratchpad(content: str) -> str:
        """Append findings to the persistent scratchpad.

        Use this after reading document pages to record key facts, numbers,
        dates, names, and conclusions. The scratchpad survives context-window
        trimming so earlier findings are not lost.

        Args:
            content: Text to append (findings, summaries, extracted data).

        Returns:
            Confirmation with current scratchpad size.
        """
        existing = _scratchpads.get(thread_id, "")
        separator = "\n---\n" if existing else ""
        _scratchpads[thread_id] = existing + separator + content
        size = len(_scratchpads[thread_id])
        logger.debug("Scratchpad %s updated: %d chars", thread_id, size)
        return f"Scratchpad updated ({size} characters total)."

    return write_scratchpad


def create_read_scratchpad_tool(thread_id: str):
    """Return a tool that reads the current scratchpad for *thread_id*."""

    @tool
    def read_scratchpad() -> str:
        """Read all findings from the persistent scratchpad.

        Returns:
            Everything written to the scratchpad so far, or a message if empty.
        """
        content = _scratchpads.get(thread_id, "")
        if not content:
            return "(Scratchpad is empty. Use write_scratchpad to record findings.)"
        return content

    return read_scratchpad


def clear_scratchpad(thread_id: str) -> None:
    """Remove the scratchpad for a given thread. Called on run completion."""
    removed = _scratchpads.pop(thread_id, None)
    if removed is not None:
        logger.info("Cleared scratchpad for thread %s (%d chars)", thread_id, len(removed))
