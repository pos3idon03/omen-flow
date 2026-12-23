"""LLM vendor pricing models."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class LLMVendor(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    vendor_name: str
    model_name: str
    input_cost_per_million_tokens: float = Field(default=0.0, ge=0.0)
    output_cost_per_million_tokens: float = Field(default=0.0, ge=0.0)
    cached_input_cost_per_million_tokens: float | None = Field(default=None, ge=0.0)
    modality: str = "chat"
    price_per_unit: float | None = Field(default=None, ge=0.0)
    created_at: datetime | None = None
    updated_at: datetime | None = None
