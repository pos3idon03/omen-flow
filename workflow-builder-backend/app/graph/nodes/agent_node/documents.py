"""Document reading tools, ID extraction, and cleanup."""

import re
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.config import get_config

from app.utils.logger import get_logger

logger = get_logger(__name__)

_PAGE_COUNT_RE = re.compile(r"uploaded\s*—\s*(\d+)\s*pages")

_DOCUMENT_READING_INSTRUCTIONS = (
    "## Document Reading Protocol (MUST FOLLOW)\n"
    "You MUST read the ENTIRE document before producing your final answer. "
    "Follow this exact cycle:\n"
    "1. Call read_document_pages(document_id, start_page=N, count=10) to read the next 10 pages.\n"
    "2. Call write_scratchpad to save a **detailed** summary of what you just read, "
    "with specific page references (e.g. 'Page 12: eligibility criteria state that…').\n"
    "3. Repeat steps 1-2 until the tool reports 'No more pages.'\n"
    "4. Only AFTER reading all pages, produce your final answer.\n\n"
    "CRITICAL RULES:\n"
    "- NEVER produce a final answer before you have read ALL pages of the document.\n"
    "- ALWAYS call write_scratchpad after each read_document_pages call.\n"
    "- Previously read pages are removed from context to save space — "
    "use read_scratchpad to review your accumulated findings.\n"
    "- To re-read specific pages for more detail, call "
    "read_document_pages(start_page=N).\n"
    "- When MULTIPLE documents are attached, you MUST read and process ALL of them. "
    "Complete the full reading cycle for each document before producing your final answer."
)

_MARKITDOWN_READING_INSTRUCTIONS = (
    "## MarkItDown Document Processing\n"
    "You have access to the markitdown_convert_to_markdown tool for document "
    "processing (PDF, DOCX, etc.). When you see a document with a "
    "`shared_filename`, call `markitdown_convert_to_markdown` with the file "
    "URI shown in the message (e.g. `uri: \"file:///workdir/filename.pdf\"` "
    "or `uri: \"file:///workdir/filename.docx\"`). The tool returns the full "
    "document content as Markdown in a single call. Use the returned "
    "Markdown to answer questions, summarize, or analyze the document.\n\n"
    "### Large Document Handling\n"
    "For very large documents, the tool result will contain:\n"
    "- A **Document Metadata** section with total line/character counts.\n"
    "- A **Table of Contents** with line numbers for each section heading.\n"
    "- The **Document Content** with as much of the body as fits.\n\n"
    "IMPORTANT: The content provided is sufficient for most tasks. "
    "If you need a specific section not included, use `read_file` with the "
    "full document path shown in the metadata and a targeted `offset`/`limit` "
    "based on the line numbers from the table of contents. "
    "Do NOT paginate through the entire document line by line — "
    "make a single targeted read for the specific section you need."
)

_DOCUMENT_ID_MARKER = "document_id:"
_SHARED_FILE_MARKER = "shared_filename:"


def _extract_text_from_messages(messages: list[Any]) -> str:
    """Concatenate text content from all HumanMessage objects."""
    parts: list[str] = []
    for msg in messages:
        if not isinstance(msg, HumanMessage):
            continue
        if isinstance(msg.content, str):
            parts.append(msg.content)
        elif isinstance(msg.content, list):
            parts.append(" ".join(
                block.get("text", "") for block in msg.content
                if isinstance(block, dict) and block.get("type") == "text"
            ))
    return "\n".join(parts)


def extract_document_ids(messages: list[Any]) -> list[str]:
    """Scan messages for document_id references injected by build_human_message."""
    ids: list[str] = []
    content = _extract_text_from_messages(messages)
    for line in content.split("\n"):
        line = line.strip()
        if _DOCUMENT_ID_MARKER in line:
            marker_pos = line.index(_DOCUMENT_ID_MARKER)
            doc_id = line[marker_pos + len(_DOCUMENT_ID_MARKER):].strip().rstrip("])")
            if doc_id:
                ids.append(doc_id)
    return ids


def extract_shared_filenames(messages: list[Any]) -> list[str]:
    """Scan messages for shared_filename references from MarkItDown uploads."""
    names: list[str] = []
    content = _extract_text_from_messages(messages)
    for line in content.split("\n"):
        line = line.strip()
        if _SHARED_FILE_MARKER in line:
            marker_pos = line.index(_SHARED_FILE_MARKER)
            fname = line[marker_pos + len(_SHARED_FILE_MARKER):].strip().rstrip("])")
            if fname:
                names.append(fname)
    return names


def extract_total_page_count(messages: list[Any]) -> int:
    """Return the sum of page counts across all detected document uploads."""
    content = _extract_text_from_messages(messages)
    return sum(int(m.group(1)) for m in _PAGE_COUNT_RE.finditer(content))


def estimate_tool_rounds_for_pages(
    total_pages: int, chunk_size: int = 10,
) -> int:
    """Estimate tool rounds needed for paginated document reading.

    Each chunk requires a read call plus a scratchpad write, i.e. 2 rounds
    per chunk.  A small buffer is added for the initial LLM planning step
    and final answer generation.
    """
    chunks = (total_pages + chunk_size - 1) // chunk_size
    return chunks * 2 + 4


def notes_owner(state: dict[str, Any]) -> str:
    """The thread whose scratchpad an agent uses.

    Only a workflow has its thread in the state. The chat and the test of one
    agent run under a thread as well, and must not share one scratchpad.
    """
    return state.get("thread_id") or get_config()["configurable"]["thread_id"]


def create_document_tools(thread_id: str) -> list[Any]:
    """Instantiate document reader + scratchpad tools bound to *thread_id*."""
    from app.features.tools.document_reader_tool import (
        create_get_document_info_tool,
        create_read_document_pages_tool,
    )
    from app.features.tools.scratchpad_tool import (
        create_read_scratchpad_tool,
        create_write_scratchpad_tool,
    )

    return [
        create_read_document_pages_tool(),
        create_get_document_info_tool(),
        create_write_scratchpad_tool(thread_id),
        create_read_scratchpad_tool(thread_id),
    ]


def append_document_reading_instructions(prompt: str | None) -> str:
    """Append document reading guidance to the system prompt."""
    if prompt:
        return f"{prompt.rstrip()}\n\n{_DOCUMENT_READING_INSTRUCTIONS}"
    return _DOCUMENT_READING_INSTRUCTIONS


def append_markitdown_instructions(prompt: str | None) -> str:
    """Append MarkItDown document processing guidance to the system prompt."""
    if prompt:
        return f"{prompt.rstrip()}\n\n{_MARKITDOWN_READING_INSTRUCTIONS}"
    return _MARKITDOWN_READING_INSTRUCTIONS


async def cleanup_document_resources(
    document_ids: list[str], thread_id: str,
) -> None:
    """Delete uploaded documents and clear the scratchpad after a run."""
    from app.features.tools.document_reader_tool import delete_document
    from app.features.tools.scratchpad_tool import clear_scratchpad

    for doc_id in document_ids:
        try:
            await delete_document(doc_id)
        except Exception as exc:
            logger.warning("Document cleanup failed for %s: %s", doc_id, type(exc).__name__)
    if thread_id:
        clear_scratchpad(thread_id)


def clear_scratchpad_only(thread_id: str) -> None:
    """Clear the scratchpad without deleting documents.

    Used by agent nodes running inside a workflow so that each agent
    starts with a fresh scratchpad while the shared documents remain
    available for downstream agents.
    """
    from app.features.tools.scratchpad_tool import clear_scratchpad

    if thread_id:
        clear_scratchpad(thread_id)
