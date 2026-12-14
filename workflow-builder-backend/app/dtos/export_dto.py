"""DTOs for the markdown export endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ConversationMessage(BaseModel):
    role: str
    content: str


class ExportMessageRequest(BaseModel):
    markdown: str = Field(..., min_length=1)
    format: Literal["docx", "html", "pdf", "pptx"]
    filename: str | None = None


class ExportConversationRequest(BaseModel):
    messages: list[ConversationMessage] = Field(..., min_length=1)
    format: Literal["docx", "html", "pdf", "pptx"]
    filename: str | None = None


class ExportResponse(BaseModel):
    signed_url: str  # begins with /api/ when the server keeps the files itself
    filename: str
