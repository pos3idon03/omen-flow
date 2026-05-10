"""Department model for company-wide organizational grouping."""

import uuid

from pydantic import BaseModel, Field


class Department(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str = Field(default="", description="Department name (e.g. Finance, HR)")
    description: str = Field(default="", description="What this department handles")
    color: str = Field(default="#4A90D9", description="Hex color for office visualization")
    icon: str = Field(default="", description="Optional icon identifier")
