"""Image OCR endpoint — extracts text from uploaded images via PaddleOCR."""

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.dtos.ocr_dto import ImageOcrResponse
from app.features.ocr_reader import read_image_ocr

router = APIRouter()

MAX_FILE_SIZE = 25 * 1024 * 1024
IMAGE_CONTENT_TYPES = {
    "image/jpeg", "image/png", "image/gif", "image/webp",
    "image/tiff", "image/bmp",
}


@router.post("/image", response_model=ImageOcrResponse)
async def ocr_image(file: UploadFile = File(...)):
    """Accept an image and return PaddleOCR-extracted text."""
    content_type = file.content_type or ""
    if content_type not in IMAGE_CONTENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported content type '{content_type}'. Expected an image.",
        )

    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File too large (max 25 MB)")

    filename = file.filename or "image.png"
    extracted = await read_image_ocr(file_bytes, filename)

    return ImageOcrResponse(
        filename=filename,
        extracted_text=extracted or "",
    )
