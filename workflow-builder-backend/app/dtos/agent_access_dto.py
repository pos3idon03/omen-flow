"""Request/Response DTOs for agent access endpoints."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field


class GrantAgentAccessRequest(BaseModel):
    """Grant a single user access to a single agent."""

    user_id: uuid.UUID = Field(
        description="UUID of the user to grant access.",
    )
    agent_id: uuid.UUID = Field(
        description="UUID of the standalone agent.",
    )
    username: str = Field(
        default="",
        description="Display username (informational).",
    )
    email: str = Field(
        default="",
        description="User email (informational).",
    )


class SyncAgentAccessEntry(BaseModel):
    """A single agent entry inside a bulk-sync request."""

    agent_id: str = Field(description="UUID of the standalone agent.")
    agent_name: str = Field(default="", description="Agent display name (informational).")


class SyncAgentAccessRequest(BaseModel):
    """Bulk-replace agent access for a user."""

    agents: list[SyncAgentAccessEntry] = Field(
        default_factory=list,
        description="The complete set of agents this user should have access to.",
    )
    username: str = Field(default="", description="Cached username for the grant rows.")
    email: str = Field(default="", description="Cached email for the grant rows.")


class AgentAccessRow(BaseModel):
    """Response model for a single agent-access grant."""

    id: uuid.UUID
    user_id: uuid.UUID
    agent_id: uuid.UUID
    username: str = ""
    email: str = ""
    created_at: Optional[str] = None


class AgentAccessListResponse(BaseModel):
    """Paginated list of agent-access grants."""

    accesses: list[AgentAccessRow] = Field(default_factory=list)
    total: int = 0
