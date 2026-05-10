"""Document reading endpoints with SSE progress streaming."""

import json
from typing import AsyncIterator

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse

from app.dtos.document_dto import DocumentReadResponse
from app.features.pdf_reader import read_pdf_pymupdf, read_pdf_pymupdf_stream
from app.features.ocr_reader import read_pdf_paddleocr, read_pdf_paddleocr_stream

router = APIRouter()

MAX_FILE_SIZE = 25 * 1024 * 1024


@router.post("/read", response_model=DocumentReadResponse)
async def read_document(
    file: UploadFile = File(...),
    method: str = Form("pymupdf"),
):
    """Read a document and return extracted text (synchronous)."""
    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File too large")

    filename = file.filename or "document.pdf"

    if method == "paddleocr":
        text = await read_pdf_paddleocr(file_bytes, filename)
    else:
        text = await read_pdf_pymupdf(file_bytes, filename)

    return DocumentReadResponse(
        filename=filename,
        method=method,
        extracted_text=text or "",
        total_pages=0,
    )


@router.post("/read/stream")
async def read_document_stream(
    file: UploadFile = File(...),
    method: str = Form("pymupdf"),
):
    """Read a document and stream SSE progress events."""
    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File too large")

    filename = file.filename or "document.pdf"

    if method == "paddleocr":
        generator = read_pdf_paddleocr_stream(file_bytes, filename)
    else:
        generator = read_pdf_pymupdf_stream(file_bytes, filename)

    async def sse_wrapper(gen: AsyncIterator[dict]) -> AsyncIterator[str]:
        async for event in gen:
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        sse_wrapper(generator),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )
