"""Request/Response DTOs for LLM vendor pricing endpoints."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Modality = Literal["chat", "image", "video", "embedding", "audio", "ocr", "decision"]
NOT_PAID_BY_TOKEN: tuple[Modality, ...] = ("image", "video")
MediaChoice = bool | int | str

_MODALITY = "What the model makes. It decides which types an LLM config of it can have."
_PRICE_PER_UNIT = "Cost in USD per image (modality image) or per second (video), for a vendor that publishes no price. "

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
    modality: Modality = Field(default="chat", description=_MODALITY)
    input_cost_per_million_tokens: float | None = Field(
        default=None,
        ge=0.0,
        description="Cost in USD per 1,000,000 input (prompt) tokens. Required, but for an image or a video model.",
        examples=[2.50],
    )
    output_cost_per_million_tokens: float | None = Field(
        default=None,
        ge=0.0,
        description="Cost in USD per 1,000,000 output (completion) tokens. Required, but for an image or a video model.",
        examples=[10.00],
    )
    cached_input_cost_per_million_tokens: float | None = Field(
        default=None,
        ge=0.0,
        description="Cost in USD per 1,000,000 input tokens from the cache of the provider. 0 is free, null is not known.",
        examples=[0.25],
    )
    price_per_unit: float | None = Field(
        default=None, ge=0.0, lt=1_000_000, description=f"{_PRICE_PER_UNIT}Null is not known.", examples=[0.04],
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
    modality: Modality | None = Field(default=None, description=_MODALITY)
    price_per_unit: float | None = Field(
        default=None, ge=0.0, lt=1_000_000, description=f"{_PRICE_PER_UNIT}An explicit null clears it.", examples=[0.04],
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


class MediaOption(BaseModel):
    """Something to choose for an image or a video."""

    name: Literal["resolution", "aspect_ratio", "quality", "output_format", "duration", "generate_audio"]
    values: list[MediaChoice]
    default: MediaChoice = Field(description="The cheapest value, used when nothing is chosen.")


class MediaPrice(BaseModel):
    usd: float
    unit: Literal["image", "second"]
    when: dict[str, MediaChoice] = Field(description="The options that this price is for: only those that change it.")


class LLMVendorModelInfoResponse(BaseModel):
    """What the provider says about a model, to fill in the form."""

    has_list: bool = Field(description="Whether the provider publishes a list of its image and video models.")
    found: bool | None = Field(description="Null when the provider publishes no list, or it could not be read now.")
    actual_modality: Modality | None = Field(default=None, description="What a model that was found makes.")
    allowed_types: list[str] = Field(description="The types that an LLM config of it can have. The first is the default.")
    input_cost_per_million_tokens: float | None = None
    output_cost_per_million_tokens: float | None = None
    cached_input_cost_per_million_tokens: float | None = None
    suggested_model: str | None = Field(default=None, description="A very similar name, when this one is not known.")
    options: list[MediaOption] = []
    prices: list[MediaPrice] = Field(default=[], description="Empty when no price is certain.")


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
    modality: Modality = Field(default="chat", description=_MODALITY)
    price_per_unit: float | None = Field(default=None, description=f"{_PRICE_PER_UNIT}Null is not known.")
    allowed_types: list[str] = Field(description="The types that an LLM config of it can have. The first is the default.")
    free_test: bool = Field(description="Whether the test of an LLM config of it makes no image or video, so that it costs nothing.")
    created_at: datetime | None = Field(
        default=None,
        description="ISO-8601 creation timestamp.",
    )
    updated_at: datetime | None = Field(
        default=None,
        description="ISO-8601 last-update timestamp.",
    )
