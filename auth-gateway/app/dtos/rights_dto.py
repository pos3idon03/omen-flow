from uuid import UUID

from pydantic import BaseModel, Field


class WorkflowRight(BaseModel):
    workflow_id: str
    access_level: str


class UserRights(BaseModel):
    """What one user may do now. Nothing in it says who they are."""

    platform_role: str | None = None
    workflow_access: list[WorkflowRight] = []


class ContactsRequest(BaseModel):
    user_ids: list[UUID] = Field(max_length=200)  # the backend asks in parts of this size


class UserContact(BaseModel):
    id: UUID
    username: str
    email: str


class UserContacts(BaseModel):
    users: list[UserContact]
