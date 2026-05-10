"""In-memory document store with TTL-based cleanup.

Uploaded documents (PDF and DOCX) are parsed once and their per-page text
is held in memory so the agent can request arbitrary page ranges on demand.

PDF extraction uses PyMuPDF or PaddleOCR.  DOCX extraction uses
``python-docx`` with paragraph-level chunking into logical pages.
"""

import asyncio
import time
import uuid
from dataclasses import dataclass, field

from app.utils.logger import get_logger

logger = get_logger(__name__)

TTL_SECONDS = 3600  # 1 hour

_VALID_PDF_METHODS = {"pymupdf", "paddleocr"}

DOCX_PAGE_CHAR_LIMIT = 3000


@dataclass
class StoredDocument:
    document_id: str
    filename: str
    pages: list[str]
    total_pages: int
    method: str = "pymupdf"
    created_at: float = field(default_factory=time.monotonic)


_store: dict[str, StoredDocument] = {}

_cleanup_task: asyncio.Task | None = None


def _extract_pages_pymupdf(file_bytes: bytes) -> list[str]:
    import fitz

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    pages = [page.get_text().strip() for page in doc]
    doc.close()
    return pages


def _extract_pages_paddleocr(file_bytes: bytes, filename: str) -> list[str]:
    from app.features.ocr_reader import _run_ppstructure

    pages, _ = _run_ppstructure(file_bytes, filename)
    return pages


def _extract_pages_docx(file_bytes: bytes) -> list[str]:
    """Extract logical pages from a DOCX file using python-docx.

    Paragraphs and table rows are collected sequentially and chunked into
    pages of roughly ``DOCX_PAGE_CHAR_LIMIT`` characters each so the agent
    can read them incrementally.
    """
    import io
    from docx import Document

    doc = Document(io.BytesIO(file_bytes))

    blocks: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            blocks.append(text)

    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            line = " | ".join(cells)
            if line.strip():
                blocks.append(line)

    pages: list[str] = []
    current_page: list[str] = []
    current_len = 0

    for block in blocks:
        if current_len + len(block) > DOCX_PAGE_CHAR_LIMIT and current_page:
            pages.append("\n".join(current_page))
            current_page = []
            current_len = 0
        current_page.append(block)
        current_len += len(block)

    if current_page:
        pages.append("\n".join(current_page))

    return pages


def _is_docx(filename: str) -> bool:
    return filename.lower().endswith(".docx") or filename.lower().endswith(".doc")


def store_document(
    file_bytes: bytes, filename: str, method: str = "pymupdf",
) -> StoredDocument:
    """Parse a document (PDF or DOCX) and store its pages."""
    if _is_docx(filename):
        pages = _extract_pages_docx(file_bytes)
        method = "docx"
    elif method == "paddleocr":
        pages = _extract_pages_paddleocr(file_bytes, filename)
    else:
        if method not in _VALID_PDF_METHODS:
            method = "pymupdf"
        pages = _extract_pages_pymupdf(file_bytes)

    doc_id = uuid.uuid4().hex
    doc = StoredDocument(
        document_id=doc_id,
        filename=filename,
        pages=pages,
        total_pages=len(pages),
        method=method,
    )
    _store[doc_id] = doc
    logger.info(
        "Stored document '%s' as %s (%d pages, method=%s)",
        filename, doc_id, len(pages), method,
    )
    return doc


store_pdf = store_document


def get_document(document_id: str) -> StoredDocument | None:
    return _store.get(document_id)


def get_pages(
    document_id: str, start: int = 1, count: int = 10,
) -> dict | None:
    """Return a page slice. *start* is 1-indexed."""
    doc = _store.get(document_id)
    if doc is None:
        return None

    start_idx = max(start - 1, 0)
    end_idx = min(start_idx + count, doc.total_pages)
    page_items = [
        {"page": start_idx + i + 1, "text": doc.pages[start_idx + i]}
        for i in range(end_idx - start_idx)
    ]
    return {
        "pages": page_items,
        "has_more": end_idx < doc.total_pages,
        "total_pages": doc.total_pages,
    }


def get_metadata(document_id: str) -> dict | None:
    doc = _store.get(document_id)
    if doc is None:
        return None
    return {
        "document_id": doc.document_id,
        "filename": doc.filename,
        "total_pages": doc.total_pages,
        "created_at": doc.created_at,
    }


def delete_document(document_id: str) -> bool:
    removed = _store.pop(document_id, None)
    if removed:
        logger.info("Deleted document %s ('%s')", document_id, removed.filename)
    return removed is not None


def _purge_expired() -> int:
    now = time.monotonic()
    expired = [
        did for did, doc in _store.items()
        if now - doc.created_at > TTL_SECONDS
    ]
    for did in expired:
        del _store[did]
    if expired:
        logger.info("Purged %d expired documents", len(expired))
    return len(expired)


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(300)  # check every 5 minutes
        _purge_expired()


def start_cleanup_task() -> None:
    global _cleanup_task
    if _cleanup_task is None or _cleanup_task.done():
        _cleanup_task = asyncio.create_task(_cleanup_loop())
        logger.info("Document store cleanup task started (TTL=%ds)", TTL_SECONDS)
