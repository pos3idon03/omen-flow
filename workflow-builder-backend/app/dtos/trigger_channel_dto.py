"""Request/Response DTOs for trigger channels and routing logs."""

import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field


class CreateChannelRequest(BaseModel):
    """Register a new trigger channel."""

    channel_type: str = Field(
        ...,
        description="Channel protocol/service type: 'email', 'telegram', 'slack', 'webhook', etc.",
        examples=["email", "telegram"],
    )
    name: str = Field(
        ...,
        description="Human-readable channel name",
        examples=["Support Inbox", "Ops Telegram Bot"],
    )
    config: dict[str, Any] = Field(
        default_factory=dict,
        description="Channel-specific configuration (e.g. email address, bot token, webhook secret)",
    )
    llm_config_id: Optional[str] = Field(
        None,
        description="UUID of the LLM configuration used for intent routing on this channel",
        examples=["c3d4e5f6-7890-abcd-ef01-234567890abc"],
    )


class UpdateChannelRequest(BaseModel):
    """Partial update for an existing trigger channel. Only supplied fields are changed."""

    name: Optional[str] = Field(
        None,
        description="New channel name",
        examples=["Support Inbox (EU)"],
    )
    config: Optional[dict[str, Any]] = Field(
        None,
        description="Replacement channel-specific configuration object",
    )
    llm_config_id: Optional[str] = Field(
        None,
        description="Updated LLM configuration UUID for intent routing",
    )


class ChannelResponse(BaseModel):
    """Full trigger channel record returned by read endpoints."""

    id: uuid.UUID = Field(
        ...,
        description="Unique channel identifier",
        examples=["d4e5f6a7-8901-bcde-f012-34567890abcd"],
    )
    channel_type: str = Field(
        ...,
        description="Channel protocol/service type",
        examples=["email"],
    )
    name: str = Field(..., description="Channel display name")
    config: dict[str, Any] = Field(
        default_factory=dict,
        description="Channel-specific configuration (sensitive values may be redacted)",
    )
    llm_config_id: Optional[uuid.UUID] = Field(
        None,
        description="LLM configuration used for intent routing, if set",
    )
    is_active: bool = Field(
        False,
        description="Whether the channel is currently listening for inbound messages",
    )
    event_key: Optional[str] = Field(
        None,
        description="Service-specific event key for matching inbound webhooks",
        examples=["evt_abc123"],
    )
    watch_expiration: Optional[str] = Field(
        None,
        description="Expiration timestamp for the external watch/subscription (ISO 8601)",
    )
    created_at: str = Field(..., description="Creation timestamp (ISO 8601)")
    updated_at: Optional[str] = Field(None, description="Last-update timestamp (ISO 8601)")


class ChannelActivateResponse(BaseModel):
    """Result of activating or deactivating a trigger channel."""

    id: uuid.UUID = Field(..., description="Channel that was acted on")
    is_active: bool = Field(..., description="Channel active state after the action")
    message: str = Field(
        "",
        description="Human-readable result summary",
        examples=["Channel activated — listening for inbound emails"],
    )


class RoutingLogResponse(BaseModel):
    """Single routing log entry recording an inbound message and how it was dispatched."""

    id: uuid.UUID = Field(..., description="Unique log entry identifier")
    channel_id: Optional[uuid.UUID] = Field(
        None,
        description="Channel that received the inbound message",
    )
    channel_type: str = Field(
        ...,
        description="Channel protocol/service type",
        examples=["email"],
    )
    incoming_message: str = Field(
        "",
        description="Preview or summary of the inbound message text",
    )
    sender_info: dict[str, Any] = Field(
        default_factory=dict,
        description="Sender metadata (e.g. email address, username, phone number)",
    )
    matched_workflows: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Workflows matched by the intent router (each entry: {workflow_id, score, reason})",
    )
    results: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Per-workflow execution results (each entry: {workflow_id, thread_id, status})",
    )
    created_at: str = Field(..., description="Log entry timestamp (ISO 8601)")


class RoutingLogListResponse(BaseModel):
    """Paginated list of routing log entries."""

    logs: list[RoutingLogResponse] = Field(
        default_factory=list,
        description="Routing log entries in reverse-chronological order",
    )
    total: int = Field(0, description="Total number of log entries matching the query")
