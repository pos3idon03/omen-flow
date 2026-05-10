"""Operational role models for approval role-based access."""

import uuid

from pydantic import BaseModel, Field


class OperationalRoleMember(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    role_id: uuid.UUID
    user_id: uuid.UUID
    username: str = ""
    email: str = ""


class OperationalRole(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str = ""
    description: str = ""
    members: list[OperationalRoleMember] = Field(default_factory=list)
