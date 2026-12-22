"""Request/Response DTOs for LLM vendor pricing endpoints."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class CreateLLMVendorRequest(BaseModel):
    """Register a new LLM model with its per-token pricing."""

    vendor_name: str = Field(
        ...,
        min_length=1,
        description="Name of the LLM provider.",
        examples=["openai"],
    )
    model_name: str = Field(
        ...,
        min_length=1,
        description="Model identifier as used in API calls.",
        examples=["gpt-4o"],
    )
    input_cost_per_million_tokens: float = Field(
        ...,
        ge=0.0,
        description="Cost in USD per 1,000,000 input (prompt) tokens.",
        examples=[2.50],
    )
    output_cost_per_million_tokens: float = Field(
        ...,
        ge=0.0,
        description="Cost in USD per 1,000,000 output (completion) tokens.",
        examples=[10.00],
    )
    cached_input_cost_per_million_tokens: float | None = Field(
        default=None,
        ge=0.0,
        description="Cost in USD per 1,000,000 input tokens from the cache of the provider. 0 is free, null is not known.",
        examples=[0.25],
    )


class UpdateLLMVendorRequest(BaseModel):
    """Partial update for an existing LLM vendor pricing record. Only supplied fields are changed."""

    vendor_name: str | None = Field(
        default=None,
        min_length=1,
        description="Updated provider name.",
        examples=["anthropic"],
    )
    model_name: str | None = Field(
        default=None,
        min_length=1,
        description="Updated model identifier.",
        examples=["claude-sonnet-4-20250514"],
    )
    input_cost_per_million_tokens: float | None = Field(
        default=None,
        ge=0.0,
        description="Updated cost in USD per 1,000,000 input tokens.",
        examples=[3.00],
    )
    output_cost_per_million_tokens: float | None = Field(
        default=None,
        ge=0.0,
        description="Updated cost in USD per 1,000,000 output tokens.",
        examples=[15.00],
    )
    cached_input_cost_per_million_tokens: float | None = Field(
        default=None,
        ge=0.0,
        description="Updated cost in USD per 1,000,000 cached input tokens. An explicit null clears it.",
        examples=[0.30],
    )


class LLMVendorPriceResponse(BaseModel):
    """The price of a model in the list of its vendor. ``None`` is a price that is not known, 0 is a free model."""

    input_cost_per_million_tokens: float | None = Field(
        description="Cost in USD per 1,000,000 input (prompt) tokens, or null when it is not known.",
        examples=[2.50],
    )
    output_cost_per_million_tokens: float | None = Field(
        description="Cost in USD per 1,000,000 output (completion) tokens, or null when it is not known.",
        examples=[10.00],
    )
    cached_input_cost_per_million_tokens: float | None = Field(
        default=None,
        description="Cost in USD per 1,000,000 cached input tokens, or null when it is not known.",
        examples=[0.25],
    )
    suggested_model: str | None = Field(
        default=None,
        description="A very similar name at the same vendor, when no price is known for this one.",
        examples=["claude-sonnet-5-5"],
    )


class LLMVendorResponse(BaseModel):
    """Full representation of an LLM vendor pricing record."""

    id: uuid.UUID = Field(
        description="Unique identifier for the pricing record.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    vendor_name: str = Field(
        description="Name of the LLM provider.",
        examples=["openai"],
    )
    model_name: str = Field(
        description="Model identifier as used in API calls.",
        examples=["gpt-4o"],
    )
    input_cost_per_million_tokens: float = Field(
        description="Cost in USD per 1,000,000 input (prompt) tokens.",
        examples=[2.50],
    )
    output_cost_per_million_tokens: float = Field(
        description="Cost in USD per 1,000,000 output (completion) tokens.",
        examples=[10.00],
    )
    cached_input_cost_per_million_tokens: float | None = Field(
        default=None,
        description="Cost in USD per 1,000,000 cached input tokens, or null when it is not known.",
        examples=[0.25],
    )
    created_at: datetime | None = Field(
        default=None,
        description="ISO-8601 creation timestamp.",
    )
    updated_at: datetime | None = Field(
        default=None,
        description="ISO-8601 last-update timestamp.",
    )
