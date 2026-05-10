from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, model_validator

from app.models.roles import PlatformRoleType, WorkflowAccessLevel


class PlatformRoleCreate(BaseModel):
    """Assign or update a platform role. Provide either user_id or username."""
    user_id: UUID | None = Field(
        default=None,
        description="Target user UUID (provide this or username)",
    )
    username: str | None = Field(
        default=None,
        description="Target username (provide this or user_id)",
        examples=["jane.doe"],
    )
    role: PlatformRoleType = Field(
        ...,
        description="Platform role: SuperAdmin, Admin, Builder, or Viewer",
        examples=["Admin"],
    )

    @model_validator(mode="after")
    def require_user_ref(self) -> "PlatformRoleCreate":
        if self.user_id is None and not (self.username and self.username.strip()):
            raise ValueError("user_id or username is required")
        return self


class PlatformRoleUpdate(BaseModel):
    role: PlatformRoleType = Field(
        ...,
        description="New platform role: SuperAdmin, Admin, Builder, or Viewer",
        examples=["Builder"],
    )


class PlatformRoleAssignmentResponse(BaseModel):
    id: UUID = Field(..., description="Assignment record ID")
    user_id: UUID = Field(..., description="Assigned user ID")
    username: str = Field(..., description="Assigned user's username", examples=["jane.doe"])
    email: str = Field(..., description="Assigned user's email", examples=["jane@example.com"])
    role: str = Field(..., description="Assigned platform role", examples=["Admin"])


class WorkflowRoleCreate(BaseModel):
    """Grant or update a user's access to a workflow. Provide either user_id or username."""
    user_id: UUID | None = Field(
        default=None,
        description="Target user UUID (provide this or username)",
    )
    username: str | None = Field(
        default=None,
        description="Target username (provide this or user_id)",
        examples=["jane.doe"],
    )
    workflow_id: str = Field(
        ..., min_length=1,
        description="Workflow to grant access to",
    )
    workflow_name: str = Field(
        default="",
        description="Human-readable workflow label",
        examples=["Support triage"],
    )
    access_level: WorkflowAccessLevel = Field(
        ...,
        description="Access level: Executor, Monitor, or None (explicit deny)",
        examples=["Executor"],
    )

    @model_validator(mode="after")
    def require_user_ref(self) -> "WorkflowRoleCreate":
        if self.user_id is None and not (self.username and self.username.strip()):
            raise ValueError("user_id or username is required")
        return self


class WorkflowRoleUpdate(BaseModel):
    workflow_name: str | None = Field(
        default=None,
        description="Updated workflow label (null to leave unchanged)",
        examples=["Support triage v2"],
    )
    access_level: WorkflowAccessLevel | None = Field(
        default=None,
        description="Updated access level (null to leave unchanged)",
        examples=["Monitor"],
    )


class WorkflowRoleAssignmentResponse(BaseModel):
    id: UUID = Field(..., description="Assignment record ID")
    user_id: UUID = Field(..., description="Assigned user ID")
    username: str = Field(..., description="Assigned user's username", examples=["jane.doe"])
    email: str = Field(..., description="Assigned user's email", examples=["jane@example.com"])
    workflow_id: str = Field(..., description="Workflow identifier")
    workflow_name: str = Field(..., description="Workflow label", examples=["Support triage"])
    access_level: str = Field(..., description="Granted access level", examples=["Executor"])


class UserWithRoleResponse(BaseModel):
    id: UUID = Field(..., description="User ID")
    username: str = Field(..., description="Username", examples=["jane.doe"])
    email: str = Field(..., description="Email address", examples=["jane@example.com"])
    created_at: datetime | None = Field(default=None, description="Account creation timestamp")
    last_sign_in_at: datetime | None = Field(default=None, description="Most recent sign-in timestamp")
    assignment_id: UUID | None = Field(default=None, description="Platform role assignment ID, if any")
    platform_role: str | None = Field(
        default=None,
        description="Assigned platform role, or null if none",
        examples=["Admin"],
    )


class AdminUserCreate(BaseModel):
    username: str = Field(
        ..., min_length=1,
        description="Username for the new user",
        examples=["new.user"],
    )
    email: EmailStr = Field(
        ...,
        description="Email for the new user",
        examples=["new.user@example.com"],
    )


class AdminUserResponse(BaseModel):
    id: UUID = Field(..., description="Newly created user ID")
    username: str = Field(..., description="Username", examples=["new.user"])
    email: str = Field(..., description="Email address", examples=["new.user@example.com"])


class AdminUserListItem(BaseModel):
    """Single user entry in the admin user list."""
    id: str = Field(..., description="User ID as string", examples=["550e8400-e29b-41d4-a716-446655440000"])
    username: str = Field(..., description="Username", examples=["jane.doe"])
    email: str = Field(..., description="Email address", examples=["jane@example.com"])


class WorkflowAccessSyncItem(BaseModel):
    workflow_id: str = Field(
        ..., min_length=1,
        description="Workflow to include in the user's access list",
    )
    workflow_name: str = Field(
        default="",
        description="Human-readable workflow label",
        examples=["Support triage"],
    )


class WorkflowAccessSync(BaseModel):
    """Replace a user's entire workflow access list with the provided workflows."""
    workflows: list[WorkflowAccessSyncItem] = Field(
        ...,
        description="Complete list of workflows the user should have access to",
    )
