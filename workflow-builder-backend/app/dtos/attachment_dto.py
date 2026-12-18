"""Request/Response DTOs for file attachment operations."""

from typing import Optional

from pydantic import BaseModel, Field


class AttachmentPayload(BaseModel):
    """Processed attachment metadata returned after upload and passed with execution requests."""

    file_url: str = Field(
        ...,
        description="Absolute signed URL for the uploaded file in the storage",
        examples=["https://xyz.supabase.co/storage/v1/object/sign/attachments/org_abc/report.pdf?token=..."],
    )
    file_type: str = Field(
        ...,
        description="Category: image, voice, excel, powerpoint, pdf, document, text",
        examples=["pdf"],
    )
    mime_type: str = Field(
        ...,
        description="Original MIME type of the file",
        examples=["application/pdf"],
    )
    original_name: str = Field(
        ...,
        max_length=255,  # as MAX_FILENAME_LENGTH of the upload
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
        description="Where the storage has the file. Its first folders say whose it is",
        examples=["people/5b1c.../pdf/0f3a..._report.pdf"],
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
        examples=["0f3a..._report.pdf"],
    )
    long_document: bool = Field(
        False,
        description="Set by the server: ``extracted_text`` is only the beginning, and an agent opens the pages",
        examples=[False],
    )
    unread: bool = Field(
        False,
        description="Set by the server: the file could not be read, which the agent is told",
        examples=[False],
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


class RefreshUrlRequest(BaseModel):
    """Request to generate a fresh signed URL for an existing stored file."""

    storage_path: Optional[str] = Field(
        None,
        description="Direct storage path (preferred). Exactly one of storage_path or signed_url is required.",
        examples=["people/5b1c.../pdf/0f3a..._report.pdf"],
    )
    signed_url: Optional[str] = Field(
        None,
        description="Previously issued signed URL from which the storage path will be extracted.",
        examples=["https://xyz.supabase.co/storage/v1/object/sign/attachments/org_abc/report.pdf?token=old"],
    )


class RefreshUrlResponse(BaseModel):
    """Fresh signed URL returned by the refresh endpoint."""

    signed_url: str = Field(
        description="New signed URL with a fresh expiry. Begins with /api/ when the server keeps the files itself.",
        examples=["https://xyz.supabase.co/storage/v1/object/sign/attachments/org_abc/report.pdf?token=new"],
    )
