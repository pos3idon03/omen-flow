"""Request/Response DTOs for trigger channels and routing logs."""

import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field


class CreateChannelRequest(BaseModel):
    """Register a new trigger channel."""

    channel_type: str = Field(
        ...,
        description="Channel protocol/service type: 'telegram' or 'slack'",
        examples=["telegram"],
    )
    name: str = Field(
        ...,
        description="Human-readable channel name",
        examples=["Support Inbox", "Ops Telegram Bot"],
    )
    config: dict[str, Any] = Field(
        default_factory=dict,
        description="Channel-specific configuration (e.g. bot token). Secrets are encrypted before storage",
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
        description=(
            "Configuration changes. A blank or missing secret keeps the stored one; "
            "'<field>_set' keys are ignored"
        ),
    )
    llm_config_id: Optional[str] = Field(
        None,
        description="Updated LLM configuration UUID for intent routing",
    )


class SetupUrls(BaseModel):
    """The two URLs the owner pastes into the Slack app settings."""

    events: str = Field(..., description="Request URL for Event Subscriptions")
    interactivity: str = Field(..., description="Request URL for Interactivity")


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
        examples=["telegram"],
    )
    name: str = Field(..., description="Channel display name")
    config: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Channel-specific configuration. Secrets are never returned; "
            "each is replaced by a '<field>_set' boolean."
        ),
    )
    is_shared: bool = Field(
        ...,
        description="True when the channel has no owner (user_id is null)",
    )
    llm_config_id: Optional[uuid.UUID] = Field(
        None,
        description="LLM configuration used for intent routing, if set",
    )
    is_active: bool = Field(
        False,
        description="Whether the channel is currently listening for inbound messages",
    )
    setup_urls: Optional[SetupUrls] = Field(
        None,
        description="Slack channels only: the URLs to paste into the Slack app",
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
    setup_urls: Optional[SetupUrls] = Field(
        None,
        description="Slack channels, on activation: the URLs to paste into the Slack app",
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
