"""Request/Response DTOs for LLM configuration endpoints."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field

from app.models.enums import LLMStatus, LLMType


class CreateLLMConfigRequest(BaseModel):
    """Register a new LLM provider configuration."""

    vendor_name: str = Field(
        ...,
        min_length=1,
        description="Model identifier as recognised by the vendor, e.g. 'gpt-4o', 'claude-sonnet-4-20250514'",
        examples=["gpt-4o", "claude-sonnet-4-20250514"],
    )
    name: str = Field(
        ...,
        min_length=1,
        description="Human-readable display name for this config",
        examples=["GPT-4o Production"],
    )
    type: LLMType = Field(
        LLMType.READ_ONLY,
        description="Permission tier. Allowed values defined by LLMType enum (e.g. READ_ONLY, READ_WRITE)",
    )
    status: LLMStatus = Field(
        LLMStatus.PRODUCTION,
        description="Deployment status. Allowed values defined by LLMStatus enum (e.g. PRODUCTION, STAGING, DISABLED)",
    )
    api_key: Optional[str] = Field(
        None,
        description="Vendor API key. Stored encrypted. Used for all providers including Vertex AI",
    )
    base_url: Optional[str] = Field(
        None,
        description="Custom base URL for self-hosted or proxy endpoints",
        examples=["https://my-proxy.example.com/v1"],
    )
    notes: Optional[str] = Field(
        None,
        max_length=2000,
        description="Free-text notes visible in the admin UI",
    )
    max_tokens: int = Field(
        4096,
        ge=1,
        description="Maximum tokens the model is allowed to generate per request",
        examples=[4096, 8192],
    )
    temperature: float = Field(
        0.0,
        ge=0.0,
        le=2.0,
        description="Sampling temperature (0 = deterministic, 2 = max randomness)",
        examples=[0.0, 0.7],
    )
    copy_credentials_from_config_id: Optional[str] = Field(
        None,
        description="Copy the API key from this existing config, which must have the same vendor_name and base_url, instead of providing it",
    )


class UpdateLLMConfigRequest(BaseModel):
    """Partial update of an existing LLM configuration."""

    vendor_name: Optional[str] = Field(
        None,
        description="New vendor model identifier (omit to keep current)",
    )
    name: Optional[str] = Field(
        None,
        description="New display name (omit to keep current)",
    )
    type: Optional[LLMType] = Field(
        None,
        description="New permission tier (omit to keep current)",
    )
    status: Optional[LLMStatus] = Field(
        None,
        description="New deployment status (omit to keep current)",
    )
    api_key: Optional[str] = Field(
        None,
        description="New API key (omit to keep current; send empty string to clear). Required with a new vendor_name or base_url",
    )
    base_url: Optional[str] = Field(
        None,
        description="New custom base URL (omit to keep current)",
    )
    notes: Optional[str] = Field(
        None,
        max_length=2000,
        description="Updated free-text notes",
    )
    max_tokens: Optional[int] = Field(
        None,
        ge=1,
        description="New max-tokens limit (omit to keep current)",
    )
    temperature: Optional[float] = Field(
        None,
        ge=0.0,
        le=2.0,
        description="New sampling temperature (omit to keep current)",
    )
    copy_credentials_from_config_id: Optional[str] = Field(
        None,
        description="Copy the API key from this existing config, which must have the same vendor_name and base_url, instead of providing it",
    )


class LLMConfigResponse(BaseModel):
    """LLM configuration as returned to the client (API key is never exposed)."""

    id: uuid.UUID = Field(..., description="Config unique identifier")
    vendor_name: str = Field(..., description="Vendor model identifier, e.g. 'gpt-4o'")
    name: str = Field(..., description="Human-readable display name")
    type: LLMType = Field(..., description="Permission tier (READ_ONLY, READ_WRITE, etc.)")
    status: LLMStatus = Field(..., description="Deployment status (PRODUCTION, STAGING, DISABLED)")
    max_tokens: int = Field(..., description="Max generation tokens per request")
    temperature: float = Field(..., description="Sampling temperature (0–2)")
    has_api_key: bool = Field(..., description="True if an API key is stored for this config")
    base_url: Optional[str] = Field(None, description="Custom base URL, if configured")
    notes: Optional[str] = Field(None, description="Free-text admin notes")


class SampleImageResponse(BaseModel):
    image: str = Field(..., description="The image as a data URL. It is not stored.")
    cost_usd: float | None = Field(default=None, description="What it has cost. Null when that is not known.")
    latency_ms: float


class TestLLMConnectionResponse(BaseModel):
    """Result of a connectivity test against an LLM configuration."""

    config_id: uuid.UUID = Field(..., description="ID of the config that was tested")
    status: str = Field(
        ...,
        description="Test outcome. Allowed values: 'ok', 'error'",
        examples=["ok", "error"],
    )
    message: str = Field(
        ...,
        description="Human-readable result detail",
        examples=["Connection successful — model responded in 230 ms"],
    )
    latency_ms: Optional[float] = Field(
        None,
        description="Round-trip latency in milliseconds (null on error)",
        examples=[230.5],
    )
