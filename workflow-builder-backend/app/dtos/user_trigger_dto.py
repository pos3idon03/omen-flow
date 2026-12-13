"""DTOs for user trigger management (chat-frontend trigger toggle)."""

from typing import Optional

from pydantic import BaseModel, Field

from app.dtos.trigger_channel_dto import SetupUrls


class Pairing(BaseModel):
    """Whether a personal bot knows its owner. It answers nobody before that, and nobody else after it."""

    needs_pairing: bool = Field(False, description="The bot does not know its owner yet, so it answers nobody")
    pairing_code: Optional[str] = Field(
        None,
        description="One-time code that the owner sends to the bot in a private chat: '/start <code>' in Telegram, "
        "'connect <code>' in Slack. Null when none is valid now; POST /user-triggers/{service}/pairing-code makes one",
    )
    pairing_expires_at: Optional[str] = Field(None, description="Until when the code works (ISO 8601)")
    pairing_url: Optional[str] = Field(None, description="Telegram only: opens the bot and sends it the code")


class UserTriggerStatusItem(Pairing):
    """Status of a single trigger-eligible service for the current user."""

    service: str = Field(
        ...,
        description="Trigger service name, e.g. telegram",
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
        description="Whether a bot is stored for this service (all its secrets are set)",
    )
    bot_name: Optional[str] = Field(None, description="Slack bot name, once verified")
    team_name: Optional[str] = Field(None, description="Slack workspace name, once verified")
    setup_urls: Optional[SetupUrls] = Field(
        None, description="Slack only: the URLs to paste into the Slack app",
    )


class UserTriggerStatusResponse(BaseModel):
    """Trigger status for all eligible services."""

    triggers: list[UserTriggerStatusItem] = Field(default_factory=list)


class ActivateUserTriggerRequest(BaseModel):
    """Request to activate a trigger for a service."""

    bot_token: Optional[str] = Field(
        None,
        description=(
            "Bot token. Required to connect; when sent for an existing bot it replaces "
            "the stored one once the service accepts it"
        ),
    )
    signing_secret: Optional[str] = Field(
        None,
        description="Slack signing secret (required to connect a Slack bot)",
    )
    llm_config_id: Optional[str] = Field(
        None,
        description="LLM config ID for the routing agent",
    )


class ActivateUserTriggerResponse(Pairing):
    """Result of activating a user trigger."""

    channel_id: str = Field(..., description="Created/activated trigger channel ID")
    service: str = Field(..., description="Trigger service name")
    is_active: bool = Field(True, description="Channel active state")
    connected: bool = Field(True, description="A bot is stored for this service")
    bot_name: Optional[str] = Field(None, description="Slack bot name")
    team_name: Optional[str] = Field(None, description="Slack workspace name")
    setup_urls: Optional[SetupUrls] = Field(
        None, description="Slack only: the URLs to paste into the Slack app",
    )


class DeactivateUserTriggerResponse(BaseModel):
    """Result of deactivating a user trigger."""

    channel_id: str = Field(..., description="Deactivated trigger channel ID")
    service: str = Field(..., description="Trigger service name")
    is_active: bool = Field(False, description="Channel active state")
