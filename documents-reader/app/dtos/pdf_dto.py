"""DTOs for the PDF session endpoints."""

from pydantic import BaseModel, Field


class PdfUploadResponse(BaseModel):
    document_id: str
    filename: str
    total_pages: int
    method: str = "pymupdf"


class PdfPageItem(BaseModel):
    page: int = Field(..., description="1-indexed page number")
    text: str


class PdfPagesResponse(BaseModel):
    pages: list[PdfPageItem]
    has_more: bool
    total_pages: int


class PdfMetadataResponse(BaseModel):
    document_id: str
    filename: str
    total_pages: int
    created_at: float
