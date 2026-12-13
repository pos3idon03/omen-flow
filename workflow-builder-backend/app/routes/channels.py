"""Channel endpoints: CRUD, activate/deactivate, and routing log listing.

These routes serve shared channels only (no owner). Personal bots, added in
the chat app, are managed through /user-triggers and are invisible here.
Changing a channel needs the builder role; reading it needs any platform role,
and only builders see the Slack setup URLs.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.trigger_channel_dto import (
    ChannelActivateResponse,
    ChannelResponse,
    CreateChannelRequest,
    RoutingLogListResponse,
    RoutingLogResponse,
    UpdateChannelRequest,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_builder_dep, require_platform_user_dep
from app.features.channels import channel_manager
from app.features.channels.channel_secrets import redact_config
from app.dal import routing_log_dal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()
_builder = [Depends(require_builder_dep)]


async def _shared_or_404(channel_id: str) -> dict:
    channel = await channel_manager.get_channel(channel_id)
    if not channel or channel.get("user_id") is not None:
        raise HTTPException(status_code=404, detail="Channel not found")
    return channel


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


@router.get("", response_model=list[ChannelResponse])
async def list_channels(auth: AuthContext = Depends(require_platform_user_dep)):
    """List the shared trigger channels."""
    channels = await channel_manager.list_channels()
    return [
        _to_response(ch, auth.can_mutate_workflows())
        for ch in channels if ch.get("user_id") is None
    ]


@router.get("/logs/recent", response_model=RoutingLogListResponse, dependencies=_builder)
async def list_routing_logs(limit: int = 50, offset: int = 0):
    """List recent message routing logs across channels."""
    logs = await routing_log_dal.list_logs(limit=limit, offset=offset)
    total = await routing_log_dal.count_logs()
    return RoutingLogListResponse(
        logs=[_log_to_response(lg) for lg in logs],
        total=total,
    )


@router.get("/{channel_id}", response_model=ChannelResponse)
async def get_channel(
    channel_id: str, auth: AuthContext = Depends(require_platform_user_dep),
):
    """Return a single shared trigger channel by ID."""
    return _to_response(await _shared_or_404(channel_id), auth.can_mutate_workflows())


@router.post("", response_model=ChannelResponse, status_code=201, dependencies=_builder)
async def create_channel(body: CreateChannelRequest):
    """Create a new trigger channel (email, Slack, Telegram, etc.)."""
    try:
        channel = await channel_manager.create_channel(body.model_dump())
        return _to_response(channel, True)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put("/{channel_id}", response_model=ChannelResponse, dependencies=_builder)
async def update_channel(channel_id: str, body: UpdateChannelRequest):
    """Update a trigger channel's name or configuration."""
    await _shared_or_404(channel_id)
    try:
        channel = await channel_manager.update_channel(
            channel_id,
            body.model_dump(exclude_none=True),
        )
        return _to_response(channel, True)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{channel_id}", status_code=204, dependencies=_builder)
async def delete_channel(channel_id: str):
    """Delete a shared trigger channel."""
    await _shared_or_404(channel_id)
    deleted = await channel_manager.delete_channel(channel_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Channel not found")


# ---------------------------------------------------------------------------
# Activate / Deactivate
# ---------------------------------------------------------------------------


@router.post("/{channel_id}/activate", response_model=ChannelActivateResponse, dependencies=_builder)
async def activate_channel(channel_id: str):
    """Activate a trigger channel to start receiving events."""
    await _shared_or_404(channel_id)
    try:
        channel = await channel_manager.activate_channel(channel_id)
        return ChannelActivateResponse(
            id=channel["id"],
            is_active=True,
            message=f"{channel['channel_type']} channel activated",
            setup_urls=channel_manager.setup_urls(channel),
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/{channel_id}/deactivate", response_model=ChannelActivateResponse, dependencies=_builder)
async def deactivate_channel(channel_id: str):
    """Deactivate a trigger channel."""
    await _shared_or_404(channel_id)
    try:
        channel = await channel_manager.deactivate_channel(channel_id)
        return ChannelActivateResponse(
            id=channel["id"],
            is_active=False,
            message="Channel deactivated",
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_response(ch: dict, show_setup_urls: bool) -> ChannelResponse:
    return ChannelResponse(
        id=ch["id"],
        channel_type=ch["channel_type"],
        name=ch["name"],
        config=redact_config(ch["channel_type"], ch.get("config") or {}),
        is_shared=ch.get("user_id") is None,
        setup_urls=channel_manager.setup_urls(ch) if show_setup_urls else None,
        llm_config_id=ch.get("llm_config_id"),
        is_active=ch.get("is_active", False),
        created_at=str(ch.get("created_at", "")),
        updated_at=str(ch["updated_at"]) if ch.get("updated_at") else None,
    )


def _log_to_response(lg: dict) -> RoutingLogResponse:
    return RoutingLogResponse(
        id=lg["id"],
        channel_id=lg.get("channel_id"),
        channel_type=lg["channel_type"],
        incoming_message=lg.get("incoming_message", ""),
        sender_info=lg.get("sender_info", {}),
        matched_workflows=lg.get("matched_workflows", []),
        results=lg.get("results", []),
        created_at=str(lg.get("created_at", "")),
    )
