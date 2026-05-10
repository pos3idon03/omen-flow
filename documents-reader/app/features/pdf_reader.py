"""PDF text extraction using PyMuPDF with page-level progress streaming."""

import os
from typing import AsyncIterator

from app.utils.logger import get_logger

logger = get_logger(__name__)

MAX_PDF_CHARS = int(os.getenv("MAX_PDF_CHARS", "100000"))


def _extract_pages(file_bytes: bytes) -> list[str]:
    """Return per-page text strings extracted via PyMuPDF."""
    import fitz

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    pages = [page.get_text().strip() for page in doc]
    doc.close()
    return pages


async def read_pdf_pymupdf(file_bytes: bytes, filename: str) -> str:
    """Extract text from a PDF using PyMuPDF (synchronous result)."""
    try:
        pages = _extract_pages(file_bytes)
    except Exception as exc:
        logger.error("PyMuPDF extraction failed for %s: %s", filename, exc)
        return f"[Could not extract content from {filename}: {exc}]"

    parts: list[str] = []
    total_chars = 0

    for idx, text in enumerate(pages):
        parts.append(f"--- Page {idx + 1} ---")
        if text:
            remaining = MAX_PDF_CHARS - total_chars
            if remaining <= 0:
                parts.append(f"... (truncated at {MAX_PDF_CHARS} characters)")
                break
            if len(text) > remaining:
                text = text[:remaining] + f"\n... (truncated at {MAX_PDF_CHARS} characters)"
            total_chars += len(text)
            parts.append(text)
        else:
            parts.append("(empty page)")

    return "\n".join(parts)


async def read_pdf_pymupdf_stream(
    file_bytes: bytes, filename: str,
) -> AsyncIterator[dict]:
    """Extract text from PDF with page-by-page SSE progress events."""
    yield {
        "type": "doc_progress",
        "filename": filename,
        "step": "reading_pages",
        "progress": 0.0,
        "method": "pymupdf",
    }

    try:
        pages = _extract_pages(file_bytes)
    except Exception as exc:
        logger.error("PyMuPDF extraction failed for %s: %s", filename, exc)
        yield {
            "type": "doc_done",
            "filename": filename,
            "method": "pymupdf",
            "extracted_text": f"[Could not extract content from {filename}: {exc}]",
            "total_pages": 0,
        }
        return

    total_pages = len(pages)
    parts: list[str] = []
    total_chars = 0

    for idx, text in enumerate(pages):
        page_num = idx + 1
        progress = page_num / max(total_pages, 1)

        yield {
            "type": "doc_progress",
            "filename": filename,
            "step": "reading_pages",
            "page": page_num,
            "total_pages": total_pages,
            "progress": round(progress * 0.9, 2),
            "method": "pymupdf",
        }

        parts.append(f"--- Page {page_num} ---")
        if text:
            remaining = MAX_PDF_CHARS - total_chars
            if remaining <= 0:
                parts.append(f"... (truncated at {MAX_PDF_CHARS} characters)")
                break
            if len(text) > remaining:
                text = text[:remaining]
            total_chars += len(text)
            parts.append(text)
        else:
            parts.append("(empty page)")

    extracted = "\n".join(parts)

    yield {
        "type": "doc_done",
        "filename": filename,
        "method": "pymupdf",
        "extracted_text": extracted,
        "total_pages": total_pages,
    }
