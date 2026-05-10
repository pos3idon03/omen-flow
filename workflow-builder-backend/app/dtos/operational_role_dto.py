"""Request/Response DTOs for operational role endpoints."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field


class CreateOperationalRoleRequest(BaseModel):
    """Create a new operational role."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Display name of the operational role.",
        examples=["Workflow Administrator"],
    )
    description: str = Field(
        default="",
        description="Free-text description of the role and its permissions.",
        examples=["Full access to create, edit, and deploy workflows."],
    )


class UpdateOperationalRoleRequest(BaseModel):
    """Partial update for an existing operational role. Only supplied fields are changed."""

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="Updated display name.",
        examples=["Senior Workflow Administrator"],
    )
    description: Optional[str] = Field(
        default=None,
        description="Updated description text.",
    )


class AddMemberRequest(BaseModel):
    """Add a user to an operational role."""

    user_id: uuid.UUID = Field(
        description="UUID of the user to add.",
        examples=["e5f6a7b8-c9d0-4e1f-a2b3-c4d5e6f7a8b9"],
    )
    username: str = Field(
        default="",
        description="Username of the user (informational, resolved server-side).",
        examples=["jdoe"],
    )
    email: str = Field(
        default="",
        description="Email of the user (informational, resolved server-side).",
        examples=["jdoe@example.com"],
    )


class MemberResponse(BaseModel):
    """A user membership within an operational role."""

    id: uuid.UUID = Field(
        description="Unique membership record identifier.",
        examples=["f6a7b8c9-d0e1-4f2a-b3c4-d5e6f7a8b9c0"],
    )
    role_id: uuid.UUID = Field(
        description="UUID of the operational role.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    user_id: uuid.UUID = Field(
        description="UUID of the member user.",
        examples=["e5f6a7b8-c9d0-4e1f-a2b3-c4d5e6f7a8b9"],
    )
    username: str = Field(
        description="Username of the member.",
        examples=["jdoe"],
    )
    email: str = Field(
        description="Email address of the member.",
        examples=["jdoe@example.com"],
    )
    created_at: Optional[str] = Field(
        default=None,
        description="ISO-8601 timestamp when the membership was created.",
        examples=["2025-04-21T10:30:00Z"],
    )


class OperationalRoleResponse(BaseModel):
    """Full representation of an operational role with its members."""

    id: uuid.UUID = Field(
        description="Unique identifier for the operational role.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    name: str = Field(
        description="Display name of the operational role.",
        examples=["Workflow Administrator"],
    )
    description: str = Field(
        description="Free-text description of the role.",
    )
    members: list[MemberResponse] = Field(
        default_factory=list,
        description="Users currently assigned to this role.",
    )
    created_at: Optional[str] = Field(
        default=None,
        description="ISO-8601 creation timestamp.",
        examples=["2025-04-21T10:30:00Z"],
    )


class OperationalRoleListResponse(BaseModel):
    """Paginated list of operational roles."""

    roles: list[OperationalRoleResponse] = Field(
        description="Operational role entries.",
    )
    total: int = Field(
        description="Total number of operational roles matching the query.",
        examples=[3],
    )
