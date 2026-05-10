"""Request/Response DTOs for file attachment operations."""

from typing import Optional

from pydantic import BaseModel, Field


class AttachmentPayload(BaseModel):
    """Processed attachment metadata returned after upload and passed with execution requests."""

    file_url: str = Field(
        ...,
        description="Signed URL for the uploaded file in Supabase Storage",
        examples=["https://xyz.supabase.co/storage/v1/object/sign/attachments/org_abc/report.pdf?token=..."],
    )
    file_type: str = Field(
        ...,
        description="Category: image, voice, excel, powerpoint, pdf, document",
        examples=["pdf"],
    )
    mime_type: str = Field(
        ...,
        description="Original MIME type of the file",
        examples=["application/pdf"],
    )
    original_name: str = Field(
        ...,
        description="Original filename as uploaded by the user",
        examples=["Q3_Sales_Report.pdf"],
    )
    extracted_text: Optional[str] = Field(
        None,
        description="Extracted text content (Excel preview, PowerPoint text, PDF text, voice transcription)",
        examples=["Total revenue: $1.2M ..."],
    )
    ocr_text: Optional[str] = Field(
        None,
        description="PaddleOCR-extracted text for PDFs (alternative to PyMuPDF extracted_text)",
        examples=["Invoice #12345 ..."],
    )
    image_url: Optional[str] = Field(
        None,
        description="Signed URL for image files, used in multimodal LLM messages",
        examples=["https://xyz.supabase.co/storage/v1/object/sign/attachments/org_abc/chart.png?token=..."],
    )
    storage_path: Optional[str] = Field(
        None,
        description="Internal storage path for cleanup",
        examples=["attachments/org_abc/report.pdf"],
    )
    document_id: Optional[str] = Field(
        None,
        description="Handle returned by documents-reader for iterative page reading (PDF or DOCX)",
        examples=["doc-a1b2c3d4"],
    )
    total_pages: Optional[int] = Field(
        None,
        description="Total page count for uploaded documents (PDF or DOCX)",
        examples=[24],
    )
    shared_filename: Optional[str] = Field(
        None,
        description="Filename on the shared volume for MarkItDown-based document processing",
        examples=["tmp_abc123_report.pdf"],
    )


class UploadResponse(BaseModel):
    """Response from the attachment upload endpoint."""

    status: str = Field(
        default="ok",
        description="Upload result status.",
        examples=["ok"],
    )
    attachment: AttachmentPayload = Field(
        description="Processed attachment metadata.",
    )


class ProcessAttachmentRequest(BaseModel):
    """Request to process a previously uploaded (raw) attachment."""

    attachment: AttachmentPayload = Field(
        description="Raw attachment metadata from a deferred upload.",
    )
    pdf_ocr_mode: str = Field(
        default="pymupdf",
        description="PDF extraction engine: pymupdf, paddleocr, markitdown, or llm_ocr",
    )
    workflow_id: Optional[str] = Field(
        None,
        description="Workflow ID for resolving pdf_ocr_mode and LLM config",
    )
    agent_id: Optional[str] = Field(
        None,
        description="Agent ID for resolving LLM config when using llm_ocr",
    )


class RefreshUrlRequest(BaseModel):
    """Request to generate a fresh signed URL for an existing stored file."""

    storage_path: Optional[str] = Field(
        None,
        description="Direct storage path (preferred). Exactly one of storage_path or signed_url is required.",
        examples=["attachments/org_abc/report.pdf"],
    )
    signed_url: Optional[str] = Field(
        None,
        description="Previously issued signed URL from which the storage path will be extracted.",
        examples=["https://xyz.supabase.co/storage/v1/object/sign/attachments/org_abc/report.pdf?token=old"],
    )


class RefreshUrlResponse(BaseModel):
    """Fresh signed URL returned by the refresh endpoint."""

    signed_url: str = Field(
        description="Newly generated signed URL with a fresh expiry.",
        examples=["https://xyz.supabase.co/storage/v1/object/sign/attachments/org_abc/report.pdf?token=new"],
    )
