"""Request/Response DTOs for department endpoints."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field


class CreateDepartmentRequest(BaseModel):
    """Create a new department for grouping agents."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Department display name",
        examples=["Engineering", "Customer Support"],
    )
    description: str = Field(
        "",
        description="Short summary of the department's purpose",
        examples=["Handles all engineering-related agents"],
    )
    color: str = Field(
        "#4A90D9",
        description="Hex colour used in the UI for this department",
        examples=["#4A90D9", "#E74C3C"],
    )
    icon: str = Field(
        "",
        description="Icon identifier or emoji for the department",
        examples=["🔧", "briefcase"],
    )


class UpdateDepartmentRequest(BaseModel):
    """Partial update for an existing department. Only supplied fields are changed."""

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="New department name",
        examples=["Engineering (Infra)"],
    )
    description: Optional[str] = Field(
        None,
        description="Updated description",
    )
    color: Optional[str] = Field(
        None,
        description="New hex colour for the department",
        examples=["#27AE60"],
    )
    icon: Optional[str] = Field(
        None,
        description="New icon identifier or emoji",
        examples=["🏗️"],
    )


class DepartmentResponse(BaseModel):
    """Full department record returned by read endpoints."""

    id: uuid.UUID = Field(
        ...,
        description="Unique department identifier",
        examples=["c3d4e5f6-7890-abcd-ef01-234567890abc"],
    )
    name: str = Field(..., description="Department name")
    description: str = Field(..., description="Department description")
    color: str = Field(
        ...,
        description="Hex colour for UI display",
        examples=["#4A90D9"],
    )
    icon: str = Field(..., description="Icon identifier or emoji")
    created_at: Optional[str] = Field(None, description="Creation timestamp (ISO 8601)")
    updated_at: Optional[str] = Field(None, description="Last-update timestamp (ISO 8601)")


class DepartmentListResponse(BaseModel):
    """Paginated list of departments."""

    departments: list[DepartmentResponse] = Field(..., description="List of department records")
    total: int = Field(..., description="Total number of departments")
