"""LLM and LLMConfig models for language model abstraction."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field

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


class LLMConfig(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    llm: LLM
    max_tokens: int = 16384
    temperature: float = 0.1
