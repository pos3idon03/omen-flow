"""Batch-summarize large PDFs so the full document is represented in context.

Reads the entire PDF with PyMuPDF, groups pages into character-budget batches,
and concurrently LLM-summarizes each batch.  Small PDFs (under the threshold)
are returned as raw extracted text with no LLM call.
"""

import asyncio
import time

from langchain_core.messages import HumanMessage, SystemMessage

from app.features.channels.document_extractor import MAX_PDF_CHARS, extract_pdf_text
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import counted_as

logger = get_logger(__name__)

BATCH_CHAR_LIMIT = 15_000
_BATCH_FALLBACK_CHARS = 4_000

_SYSTEM_PROMPT = (
    "You are a document summariser. Condense the following PDF excerpt into a "
    "shorter version that preserves all key facts, numbers, names, dates, "
    "tables, and structural elements. Keep it under 40% of the original "
    "length. Output ONLY the summary, no preamble."
)


def _extract_all_pages(file_bytes: bytes) -> list[str]:
    """Return a list of per-page text strings extracted via PyMuPDF."""
    import fitz

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    pages = [page.get_text().strip() for page in doc]
    doc.close()
    return pages


def _group_pages_into_batches(
    pages: list[str],
    limit: int = BATCH_CHAR_LIMIT,
) -> list[tuple[int, int, str]]:
    """Group pages into batches that stay under *limit* characters.

    Returns a list of ``(start_page_1indexed, end_page_1indexed, text)``
    tuples.
    """
    batches: list[tuple[int, int, str]] = []
    current_parts: list[str] = []
    current_chars = 0
    batch_start = 1

    for idx, text in enumerate(pages):
        page_num = idx + 1
        page_len = len(text)

        if current_chars + page_len > limit and current_parts:
            batches.append((batch_start, page_num - 1, "\n\n".join(current_parts)))
            current_parts = []
            current_chars = 0
            batch_start = page_num

        current_parts.append(text)
        current_chars += page_len

    if current_parts:
        batches.append((batch_start, len(pages), "\n\n".join(current_parts)))

    return batches


async def _get_summary_llm():
    """Resolve the system LLM for PDF summarisation."""
    from app.features.settings.settings_manager import get_system_llm_config
    from app.features.workflow.llm_provider import init_chat_llm_from_db

    llm_config = await get_system_llm_config("primary")
    return init_chat_llm_from_db(llm_config)


@counted_as("document_summaries")
async def _summarize_batch(
    batch_text: str,
    start_page: int,
    end_page: int,
    total_pages: int,
    filename: str,
    llm: object,
) -> str:
    """Summarize a single batch via LLM. Falls back to truncated raw text."""
    page_label = (
        f"Page {start_page}" if start_page == end_page
        else f"Pages {start_page}-{end_page}"
    )

    try:
        response = await llm.ainvoke([
            SystemMessage(content=_SYSTEM_PROMPT),
            HumanMessage(content=(
                f"PDF: {filename} | {page_label} of {total_pages}\n\n"
                f"{batch_text}"
            )),
        ])
        summary = extract_text_content(response.content)
        summary = summary.strip()
        logger.debug(
            "Batch %s summarized: %d -> %d chars",
            page_label, len(batch_text), len(summary),
        )
        return f"--- {page_label} (summary) ---\n{summary}"
    except Exception as exc:
        logger.warning(
            "LLM summarization failed for %s of a PDF, using truncated fallback: %s",
            page_label, type(exc).__name__,
        )
        truncated = batch_text[:_BATCH_FALLBACK_CHARS]
        return (
            f"--- {page_label} (truncated) ---\n{truncated}\n"
            f"... (summarization failed, truncated at {_BATCH_FALLBACK_CHARS} chars)"
        )


async def summarize_pdf_batches(file_bytes: bytes, filename: str) -> str:
    """Extract and batch-summarize a PDF.

    If the total extracted text is within ``MAX_PDF_CHARS`` the raw text is
    returned directly (via ``extract_pdf_text``).  For larger documents the
    text is split into batches and each batch is summarized concurrently.
    """
    t0 = time.monotonic()

    try:
        pages = _extract_all_pages(file_bytes)
    except Exception as exc:
        logger.error("PyMuPDF extraction failed: %s", type(exc).__name__)
        return f"[Could not extract content from {filename}: {exc}]"

    total_chars = sum(len(p) for p in pages)
    total_pages = len(pages)

    if total_chars <= MAX_PDF_CHARS:
        logger.info(
            "PDF (%d pages, %d chars) under threshold – returning raw text",
            total_pages, total_chars,
        )
        return extract_pdf_text(file_bytes, filename)

    batches = _group_pages_into_batches(pages)
    logger.info(
        "PDF: %d pages, %d chars -> %d batches for summarization",
        total_pages, total_chars, len(batches),
    )

    llm = await _get_summary_llm()

    tasks = [
        _summarize_batch(text, start, end, total_pages, filename, llm)
        for start, end, text in batches
    ]
    summaries = await asyncio.gather(*tasks)

    header = f"PDF file: {filename}\nTotal pages: {total_pages}\n"
    result = header + "\n\n".join(summaries)

    elapsed = time.monotonic() - t0
    logger.info(
        "PDF batch-summarized: %d -> %d chars (%d batches, %.1fs)",
        total_chars, len(result), len(batches), elapsed,
    )
    return result
