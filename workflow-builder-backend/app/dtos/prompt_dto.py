"""Request/Response DTOs for prompt library endpoints."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field


class CreatePromptRequest(BaseModel):
    """Add a new prompt template to the library."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Display name for the prompt template",
        examples=["Customer Email Responder"],
    )
    role: str = Field(
        "",
        description="System role / persona the LLM should adopt",
        examples=["You are a senior customer-support specialist."],
    )
    task: str = Field(
        "",
        description="Execution protocol (SOP) — step-by-step instructions for the agent",
    )
    constraints: str = Field(
        "",
        description="Rules and limitations the LLM must follow (tone, length, etc.)",
    )
    structure: str = Field(
        "",
        description="Expected output structure or format (e.g. JSON schema, bullet list)",
    )
    examples: str = Field(
        "",
        description="Free-text example input/output pairs to guide the LLM",
    )
    source: Optional[str] = Field(
        None,
        description="Origin of the prompt: 'user' for user-created, or a system identifier",
        examples=["user", "system"],
    )


class UpdatePromptRequest(BaseModel):
    """Partial update for an existing prompt template. Only supplied fields are changed."""

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="New prompt name",
        examples=["Customer Email Responder v2"],
    )
    role: Optional[str] = Field(None, description="Updated system role / persona")
    task: Optional[str] = Field(None, description="Updated execution protocol (SOP)")
    constraints: Optional[str] = Field(None, description="Updated constraints and rules")
    structure: Optional[str] = Field(None, description="Updated output structure description")
    examples: Optional[str] = Field(None, description="Updated example input/output text")
    change_summary: Optional[str] = Field(
        None,
        exclude=True,
        description="Internal-only note describing the change; excluded from serialisation",
    )


class PromptResponse(BaseModel):
    """Full prompt template record returned by read endpoints."""

    id: uuid.UUID = Field(
        ...,
        description="Unique prompt identifier",
        examples=["d4e5f6a7-8901-bcde-f012-34567890abcd"],
    )
    name: str = Field(..., description="Prompt name")
    role: str = Field(..., description="System role / persona")
    task: str = Field(..., description="Execution protocol (SOP)")
    constraints: str = Field(..., description="Rules and limitations")
    structure: str = Field(..., description="Expected output structure")
    examples: str = Field(
        "",
        description="Example input/output text",
    )
    source: str = Field(
        "user",
        description="Origin of the prompt: 'user' or a system identifier",
        examples=["user"],
    )
    created_at: Optional[str] = Field(None, description="Creation timestamp (ISO 8601)")
    updated_at: Optional[str] = Field(None, description="Last-update timestamp (ISO 8601)")


class PromptListResponse(BaseModel):
    """Paginated list of prompt templates."""

    prompts: list[PromptResponse] = Field(..., description="List of prompt records")
    total: int = Field(..., description="Total number of prompt templates")
