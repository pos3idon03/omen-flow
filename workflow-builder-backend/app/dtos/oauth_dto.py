"""Request/Response DTOs for OAuth integration endpoints."""

from pydantic import BaseModel, Field


class OAuthSessionResponse(BaseModel):
    """Nango session token returned after initiating an OAuth flow."""

    session_token: str = Field(
        ...,
        description="Nango session token for the OAuth popup",
        examples=["nango_sess_abc123"],
    )


class OAuthConnectionResponse(BaseModel):
    """Result of verifying or saving an OAuth connection."""

    connected: bool = Field(
        ...,
        description="Whether the connection was established",
        examples=[True],
    )
    connection_id: str | None = Field(
        default=None,
        description="Nango connection identifier",
        examples=["conn_xyz789"],
    )
    source_tool: str | None = Field(
        default=None,
        description="Tool integration key",
        examples=["gmail"],
    )
    message: str | None = Field(
        default=None,
        description="Human-readable status message",
        examples=["Connection verified successfully"],
    )


class OAuthStatusItem(BaseModel):
    """Connection status for a single OAuth integration."""

    source_tool: str = Field(
        ...,
        description="Tool integration key",
        examples=["gmail"],
    )
    integration_id: str | None = Field(
        default=None,
        description="Nango integration ID",
        examples=["gmail-integration"],
    )
    label: str = Field(
        default="",
        description="Human-readable integration label",
        examples=["Gmail"],
    )
    connected: bool = Field(
        ...,
        description="Whether the user has an active connection",
        examples=[True],
    )
    connected_at: str | None = Field(
        default=None,
        description="ISO timestamp of connection establishment",
        examples=["2025-04-21T10:30:00Z"],
    )


class OAuthDeleteResponse(BaseModel):
    """Acknowledgement of a disconnected OAuth integration."""

    deleted: bool = Field(
        default=True,
        description="Whether the disconnection succeeded",
        examples=[True],
    )


class OAuthStartResponse(BaseModel):
    """OAuth authorization URL returned by start endpoints."""

    auth_url: str = Field(
        ...,
        description="OAuth authorization URL to redirect the user to",
        examples=["https://accounts.google.com/o/oauth2/v2/auth?..."],
    )


class OAuthRefreshSummaryResponse(BaseModel):
    """Summary of a bulk token refresh operation."""

    total: int = Field(..., description="Total connections processed")
    refreshed: int = Field(..., description="Successfully refreshed")
    failed: int = Field(..., description="Failed to refresh")


class OAuthHealthItem(BaseModel):
    """Token health status for a single connection."""

    source_tool: str
    connection_id: str
    last_token_refresh_at: str | None = None
    last_token_refresh_error: str | None = None
