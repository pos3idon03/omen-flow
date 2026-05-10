"""DTOs for user trigger management (chat-frontend trigger toggle)."""

from typing import Optional

from pydantic import BaseModel, Field


class UserTriggerStatusItem(BaseModel):
    """Status of a single trigger-eligible service for the current user."""

    service: str = Field(
        ...,
        description="Trigger service name: gmail, outlook, telegram, whatsapp, google_calendar",
    )
    is_active: bool = Field(
        False,
        description="Whether the user has an active trigger channel for this service",
    )
    channel_id: Optional[str] = Field(
        None,
        description="ID of the active trigger channel, if any",
    )
    connected: bool = Field(
        False,
        description="Whether the user has a Nango OAuth connection for this service",
    )


class UserTriggerStatusResponse(BaseModel):
    """Trigger status for all eligible services."""

    triggers: list[UserTriggerStatusItem] = Field(default_factory=list)


class ActivateUserTriggerRequest(BaseModel):
    """Request to activate a trigger for a service."""

    bot_token: Optional[str] = Field(
        None,
        description="Bot token for Telegram (required only for telegram service)",
    )
    llm_config_id: Optional[str] = Field(
        None,
        description="LLM config ID for the routing agent",
    )


class ActivateUserTriggerResponse(BaseModel):
    """Result of activating a user trigger."""

    channel_id: str = Field(..., description="Created/activated trigger channel ID")
    service: str = Field(..., description="Trigger service name")
    is_active: bool = Field(True, description="Channel active state")


class DeactivateUserTriggerResponse(BaseModel):
    """Result of deactivating a user trigger."""

    channel_id: str = Field(..., description="Deactivated trigger channel ID")
    service: str = Field(..., description="Trigger service name")
    is_active: bool = Field(False, description="Channel active state")
