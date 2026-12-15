"""PII detection data models."""

from enum import Enum

from pydantic import BaseModel, Field


class PIIType(str, Enum):
    EMAIL = "email"
    CREDIT_CARD = "credit_card"
    PHONE = "phone"
    SSN = "ssn"
    IP = "ip"
    API_KEY = "api_key"


class PIIStrategy(str, Enum):
    REDACT = "redact"
    MASK = "mask"
    BLOCK = "block"


class PIIMatch(BaseModel):
    pii_type: PIIType
    value: str
    start: int
    end: int


class PIIGuardConfig(BaseModel):
    enabled: bool = False
    strategy: PIIStrategy = PIIStrategy.REDACT
    pii_types: list[PIIType] = Field(default_factory=list)
    apply_to_input: bool = True
    apply_to_output: bool = False
    hold_back_images: bool = Field(
        False, description="Images cannot be checked for personal data, so they are not sent to a model",
    )
    whitelisted_emails: list[str] = Field(default_factory=list)
