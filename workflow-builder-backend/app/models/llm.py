"""LLM and LLMConfig models for language model abstraction."""

import uuid
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints

from app.models.enums import LLMStatus, LLMType


class LLM(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    vendor_name: str
    name: str
    type: LLMType = LLMType.READ_ONLY
    status: LLMStatus = LLMStatus.PRODUCTION
    api_key: Optional[str] = None
    base_url: Optional[str] = None

    def update_api_key(self, api_key: str) -> None:
        self.api_key = api_key

    def update_name(self, name: str) -> None:
        self.name = name

    def update_type(self, llm_type: LLMType) -> None:
        self.type = llm_type

    def update_status(self, status: LLMStatus) -> None:
        self.status = status


_Choice = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9.:_-]{1,20}$")]


class MediaOptions(BaseModel):
    """What an agent chose for its images or videos. What is left out is the cheapest that its model offers."""

    model_config = ConfigDict(extra="forbid")

    resolution: _Choice | None = None
    aspect_ratio: _Choice | None = None
    quality: _Choice | None = None
    output_format: _Choice | None = None
    duration: Annotated[int, Field(strict=True, gt=0, le=3600)] | None = None  # in seconds
    generate_audio: StrictBool | None = None


class LLMConfig(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    llm: LLM
    max_tokens: int = 16384
    temperature: float = 0.1
    media_options: MediaOptions = Field(default_factory=MediaOptions)
