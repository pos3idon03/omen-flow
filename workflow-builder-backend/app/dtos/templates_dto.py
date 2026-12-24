"""Request/Response DTOs for document template endpoints."""

import uuid
from typing import Annotated, Optional

from pydantic import BaseModel, Field, StringConstraints


class PaletteColor(BaseModel):
    """One color of a palette."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)] = Field(examples=["Red"])
    hex: Annotated[str, StringConstraints(to_upper=True, pattern=r"^#[0-9A-Fa-f]{6}$")] = Field(examples=["#DC1C2E"])


Colors = Annotated[list[PaletteColor], Field(min_length=1, max_length=12)]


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
        description="Pre-signed download URL (time-limited), empty for a palette. Begins with /api/ when the server keeps the files itself.",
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
    colors: list[PaletteColor] = Field(
        default_factory=list,
        description="The colors of a palette. Empty for all others.",
    )
    width: Optional[int] = Field(default=None, description="Width in pixels, of an image or logo.")
    height: Optional[int] = Field(default=None, description="Height in pixels, of an image or logo.")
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


class CreatePaletteRequest(BaseModel):
    """A new color palette."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(examples=["Brand"])
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    colors: Colors


class TemplateUsesResponse(BaseModel):
    """Who uses a template, by name."""

    agents: list[str]
    workflows: list[str]


class UpdateTemplateRequest(BaseModel):
    """Partial update for an existing template. Only supplied fields are changed."""

    name: Optional[str] = Field(
        default=None,
        description="Updated display name.",
        examples=["Quarterly Sales Report"],
    )
    category: Optional[str] = Field(
        default=None,
        description="Updated template category. A document, an image, a logo and a palette stay what they are.",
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
    colors: Optional[Colors] = Field(default=None, description="All colors of a palette, instead of those it has.")
    is_default: Optional[bool] = Field(
        default=None,
        description="Set or unset this template as the category default.",
        examples=[True],
    )
