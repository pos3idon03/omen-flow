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
