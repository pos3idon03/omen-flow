"""Pydantic input models for PDF conversion tools."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from pdf_mcp.utils import SUPPORTED_INPUT_EXTENSIONS

import os


class ConvertFileInput(BaseModel):
    """Input for converting a local file to PDF."""

    filename: str = Field(
        ...,
        description="Name of the .docx or .pptx file in the shared workdir.",
    )

    @field_validator("filename")
    @classmethod
    def validate_extension(cls, v: str) -> str:
        ext = os.path.splitext(v.strip())[1].lower()
        if ext not in SUPPORTED_INPUT_EXTENSIONS:
            raise ValueError(
                f"unsupported extension '{ext}'. "
                f"Allowed: {', '.join(sorted(SUPPORTED_INPUT_EXTENSIONS))}"
            )
        return v.strip()


class ConvertUrlInput(BaseModel):
    """Input for downloading a remote document and converting it to PDF."""

    url: str = Field(
        ...,
        description="URL pointing to a .docx or .pptx file.",
    )
    output_filename: str | None = Field(
        default=None,
        description=(
            "Optional PDF output filename. If omitted, the name is derived "
            "from the URL."
        ),
    )
