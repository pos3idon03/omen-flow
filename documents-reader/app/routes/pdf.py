"""Document session endpoints: upload, paginated reading, metadata, cleanup.

Supports PDF and DOCX files.  PDFs are extracted via PyMuPDF or PaddleOCR;
DOCX files are extracted via ``python-docx`` with paragraph-level chunking.
"""

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from app.dtos.pdf_dto import (
    PdfMetadataResponse,
    PdfPagesResponse,
    PdfUploadResponse,
)
from app.features.pdf_store import (
    DocumentNotSavedError,
    DocumentTooBigError,
    delete_document,
    get_metadata,
    get_pages,
    store_document,
)

router = APIRouter()

MAX_FILE_SIZE = 25 * 1024 * 1024  # 25 MB

_PDF_MIMES = {"application/pdf"}
_DOCX_MIMES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
}
_ACCEPTED_MIMES = _PDF_MIMES | _DOCX_MIMES


def _is_accepted_file(content_type: str, filename: str) -> bool:
    if content_type in _ACCEPTED_MIMES:
        return True
    lower = filename.lower()
    return lower.endswith(".pdf") or lower.endswith(".docx") or lower.endswith(".doc")


@router.post("/upload", response_model=PdfUploadResponse)
async def upload_document(
    file: UploadFile = File(...),
    method: str = Form("pymupdf"),
):
    """Accept a PDF or DOCX, parse all pages, and return a document handle.

    The ``method`` form field controls the PDF extraction engine:
    ``"pymupdf"`` (default) for fast text-layer extraction, or
    ``"paddleocr"`` for visual OCR.  DOCX files are always extracted
    via ``python-docx`` regardless of method.
    """
    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File too large (max 25 MB)")

    content_type = file.content_type or ""
    filename = file.filename or "document"

    if not _is_accepted_file(content_type, filename):
        raise HTTPException(
            status_code=400,
            detail="Only PDF and DOCX files are accepted",
        )

    try:
        doc = store_document(file_bytes, filename, method=method)
    except DocumentNotSavedError as exc:
        raise HTTPException(status_code=507, detail=str(exc))
    except DocumentTooBigError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Failed to parse document: {exc}",
        )

    return PdfUploadResponse(
        document_id=doc.document_id,
        filename=doc.filename,
        total_pages=doc.total_pages,
        method=doc.method,
    )


@router.get("/{document_id}/pages", response_model=PdfPagesResponse)
async def read_pages(
    document_id: str,
    start: int = Query(1, ge=1, description="1-indexed start page"),
    count: int = Query(10, ge=1, le=50, description="Number of pages to return"),
):
    """Return extracted text for a range of pages."""
    result = get_pages(document_id, start=start, count=count)
    if result is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return PdfPagesResponse(**result)


@router.get("/{document_id}/metadata", response_model=PdfMetadataResponse)
async def read_metadata(document_id: str):
    """Return document metadata (filename, page count)."""
    meta = get_metadata(document_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return PdfMetadataResponse(**meta)


@router.delete("/{document_id}", status_code=204)
async def remove_document(document_id: str):
    """Delete a stored document."""
    deleted = delete_document(document_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
