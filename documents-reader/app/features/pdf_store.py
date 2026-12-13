"""Document store on disk with TTL-based cleanup.

Uploaded documents (PDF and DOCX) are parsed once and their per-page text
is kept in a file so the agent can request arbitrary page ranges on demand,
also after a restart. A run deletes its documents when it ends; the cleanup is
for those that were left. They are kept for days because a run can wait that
long for an approval.

Each file has the name of its document id, which only this module makes.

PDF extraction uses PyMuPDF or PaddleOCR.  DOCX extraction uses
``python-docx`` with paragraph-level chunking into logical pages.
"""

import asyncio
import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.utils.logger import get_logger

logger = get_logger(__name__)

TTL_SECONDS = 7 * 24 * 3600
DOCUMENTS_DIR = Path(os.getenv("DOCUMENTS_DIR", "data/documents"))

_DOCUMENT_ID = re.compile(r"[0-9a-f]{32}")

_VALID_PDF_METHODS = {"pymupdf", "paddleocr"}

DOCX_PAGE_CHAR_LIMIT = 3000
MAX_UNPACKED = 200 * 1024 * 1024  # bytes: a DOCX is a ZIP file, and a small one can hold gigabytes


class DocumentTooBigError(RuntimeError):
    """The document is small, but not what is packed in it."""


class DocumentNotSavedError(RuntimeError):
    """The document was read, but there was no place for it on the disk."""


@dataclass
class StoredDocument:
    document_id: str
    filename: str
    pages: list[str]
    total_pages: int
    method: str = "pymupdf"
    created_at: float = field(default_factory=time.time)


_cleanup_task: asyncio.Task | None = None


def _path_of(document_id: str) -> Path | None:
    """The file of a document. None for anything that is not an id of this store, such as a path."""
    return DOCUMENTS_DIR / f"{document_id}.json" if _DOCUMENT_ID.fullmatch(document_id) else None


def _save(doc: StoredDocument) -> None:
    """Write the whole file or none, so that a reader never finds a part of it."""
    path = _path_of(doc.document_id)
    unfinished = path.with_suffix(".tmp")
    try:
        DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)
        unfinished.write_text(json.dumps(asdict(doc)))
        os.replace(unfinished, path)
    except OSError as exc:
        unfinished.unlink(missing_ok=True)
        logger.error("Document %s not saved: %s", doc.document_id, exc.strerror)
        raise DocumentNotSavedError("The document could not be saved") from exc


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
    import zipfile

    from docx import Document

    with zipfile.ZipFile(io.BytesIO(file_bytes)) as packed:  # it unpacks no more than the sizes given there
        if sum(entry.file_size for entry in packed.infolist()) > MAX_UNPACKED:
            raise DocumentTooBigError("The document is too big when it is unpacked")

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
    _save(doc)
    logger.info(
        "Stored document '%s' as %s (%d pages, method=%s)",
        filename, doc_id, len(pages), method,
    )
    return doc


store_pdf = store_document


def get_document(document_id: str) -> StoredDocument | None:
    path = _path_of(document_id)
    try:
        return StoredDocument(**json.loads(path.read_text())) if path else None
    except FileNotFoundError:
        return None


def get_pages(
    document_id: str, start: int = 1, count: int = 10,
) -> dict | None:
    """Return a page slice. *start* is 1-indexed."""
    doc = get_document(document_id)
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
    doc = get_document(document_id)
    if doc is None:
        return None
    return {
        "document_id": doc.document_id,
        "filename": doc.filename,
        "total_pages": doc.total_pages,
        "created_at": doc.created_at,
    }


def delete_document(document_id: str) -> bool:
    path = _path_of(document_id)
    try:
        if path is None:
            return False
        path.unlink()
    except FileNotFoundError:
        return False
    logger.info("Deleted document %s", document_id)
    return True


def _purge_expired() -> int:
    """Delete the files that are too old, also one that was left unfinished."""
    oldest, purged = time.time() - TTL_SECONDS, 0
    for path in DOCUMENTS_DIR.glob("*"):
        try:
            if path.stat().st_mtime < oldest:
                path.unlink()
                purged += 1
        except FileNotFoundError:  # its run ended just now
            continue
    if purged:
        logger.info("Purged %d expired documents", purged)
    return purged


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(300)  # check every 5 minutes
        try:
            _purge_expired()
        except OSError as exc:
            logger.error("Expired documents not purged: %s", exc.strerror)


def start_cleanup_task() -> None:
    global _cleanup_task
    if _cleanup_task is None or _cleanup_task.done():
        _cleanup_task = asyncio.create_task(_cleanup_loop())
        logger.info("Document store cleanup task started (TTL=%ds)", TTL_SECONDS)
