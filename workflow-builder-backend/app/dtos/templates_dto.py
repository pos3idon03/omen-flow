"""Request/Response DTOs for document template endpoints."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field


class TemplateResponse(BaseModel):
    """Full representation of a document template."""

    id: uuid.UUID = Field(
        description="Unique identifier for the template.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    name: str = Field(
        description="Display name of the template.",
        examples=["Monthly Sales Report"],
    )
    category: str = Field(
        description="Template category for grouping.",
        examples=["reports"],
    )
    file_type: str = Field(
        description="File format of the template (e.g. 'pdf', 'docx', 'xlsx').",
        examples=["pdf"],
    )
    file_size: int = Field(
        default=0,
        description="File size in bytes.",
        examples=[204800],
    )
    storage_path: str = Field(
        default="",
        description="Internal path in the file storage.",
        examples=["templates/org_abc/monthly_report.pdf"],
    )
    signed_url: str = Field(
        default="",
        description="Pre-signed download URL (time-limited). Begins with /api/ when the server keeps the files itself.",
    )
    description: str = Field(
        default="",
        description="Free-text description of the template.",
        examples=["Standard monthly sales report template with charts."],
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Free-form tags for filtering.",
        examples=[["finance", "monthly"]],
    )
    markdown_content: str = Field(
        default="",
        description="Markdown-rendered content of the template, if available.",
    )
    is_default: bool = Field(
        default=False,
        description="Whether this is the default template for its category.",
        examples=[False],
    )
    created_at: Optional[str] = Field(
        default=None,
        description="ISO-8601 creation timestamp.",
        examples=["2025-04-21T10:30:00Z"],
    )
    updated_at: Optional[str] = Field(
        default=None,
        description="ISO-8601 last-update timestamp.",
        examples=["2025-04-21T14:15:00Z"],
    )


class UpdateTemplateRequest(BaseModel):
    """Partial update for an existing template. Only supplied fields are changed."""

    name: Optional[str] = Field(
        default=None,
        description="Updated display name.",
        examples=["Quarterly Sales Report"],
    )
    category: Optional[str] = Field(
        default=None,
        description="Updated template category.",
        examples=["reports"],
    )
    description: Optional[str] = Field(
        default=None,
        description="Updated description text.",
    )
    tags: Optional[list[str]] = Field(
        default=None,
        description="Replacement tag list (full overwrite).",
        examples=[["finance", "quarterly"]],
    )
    is_default: Optional[bool] = Field(
        default=None,
        description="Set or unset this template as the category default.",
        examples=[True],
    )
