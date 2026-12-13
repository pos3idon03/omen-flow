"""User trigger management endpoints for chat-frontend.

Allows users to activate/deactivate trigger channels from the
Connected Accounts settings page.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.dal import trigger_channel_dal
from app.dtos.user_trigger_dto import (
    ActivateUserTriggerRequest,
    ActivateUserTriggerResponse,
    DeactivateUserTriggerResponse,
    Pairing,
    UserTriggerStatusItem,
    UserTriggerStatusResponse,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_platform_user_dep
from app.features.channels import channel_manager, pairing
from app.features.settings.settings_manager import get_system_llm_config
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

TRIGGER_ELIGIBLE_SERVICES = ["telegram", "slack"]


async def _state(channel: dict | None) -> dict:
    """Fields every user-trigger response reports about a channel."""
    config = (channel or {}).get("config") or {}
    connected = channel_manager.is_connected(channel)
    return {
        **(await pairing.state(channel) if connected else {}),
        "connected": connected,
        "bot_name": config.get("bot_name") if channel else None,
        "team_name": config.get("team_name") if channel else None,
        "setup_urls": channel_manager.setup_urls(channel) if channel else None,
    }


def _require_service(service: str) -> None:
    if service not in TRIGGER_ELIGIBLE_SERVICES:
        raise HTTPException(status_code=400, detail=f"Invalid trigger service: {service}")


def _require_user_id(auth: AuthContext) -> str:
    if not auth.user_id:
        raise HTTPException(status_code=403, detail="A signed-in user is required")
    return auth.user_id


@router.get("/status", response_model=UserTriggerStatusResponse)
async def get_trigger_status(auth: AuthContext = Depends(require_platform_user_dep)):
    """Return trigger activation status for all eligible services."""
    user_channels = await trigger_channel_dal.list_by_user(_require_user_id(auth))
    channel_by_type = {ch["channel_type"]: ch for ch in user_channels}

    items: list[UserTriggerStatusItem] = []
    for service in TRIGGER_ELIGIBLE_SERVICES:
        channel = channel_by_type.get(service)
        items.append(UserTriggerStatusItem(
            service=service,
            is_active=bool(channel and channel.get("is_active")),
            channel_id=channel["id"] if channel else None,
            **await _state(channel),
        ))

    return UserTriggerStatusResponse(triggers=items)


@router.post("/{service}/activate", response_model=ActivateUserTriggerResponse)
async def activate_trigger(
    service: str,
    body: ActivateUserTriggerRequest | None = None,
    auth: AuthContext = Depends(require_platform_user_dep),
):
    """Connect the caller's bot with the token in the request and start it.

    A token sent here is stored for a new, inactive or active bot alike, once
    the service accepts it. A rejected token changes nothing.
    """
    _require_service(service)
    user_id = _require_user_id(auth)

    incoming: dict[str, str] = {}
    for field in ("bot_token", "signing_secret"):
        value = getattr(body, field, None) if body else None
        if value and value.strip() and (field == "bot_token" or service == "slack"):
            incoming[field] = value

    try:
        existing = await trigger_channel_dal.get_by_user_and_type(user_id, service)

        if existing:
            if not existing.get("llm_config_id") and not existing.get("is_active"):
                await _backfill_llm_config(existing["id"])
            result = await channel_manager.activate_channel(existing["id"], config=incoming)
        else:
            result = await _create_and_activate(service, user_id, incoming, body)

        if pairing.needs_pairing(result):
            await _new_code(result)  # connected all the same when that fails: the owner can ask for a code again
        return ActivateUserTriggerResponse(
            channel_id=result["id"],
            service=service,
            is_active=True,
            **await _state(result),
        )

    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


async def _new_code(channel: dict) -> bool:
    try:
        await pairing.new_code(channel)
        return True
    except Exception as exc:
        logger.error("No pairing code made: channel=%s error=%s", channel["id"], type(exc).__name__)
        return False


async def _backfill_llm_config(channel_id: str) -> None:
    try:
        primary_llm = await get_system_llm_config("primary")
        await channel_manager.update_channel(
            channel_id, {"llm_config_id": str(primary_llm["id"])},
        )
    except Exception:
        logger.warning("Could not backfill LLM config for channel %s", channel_id)


async def _create_and_activate(
    service: str,
    user_id: str,
    incoming: dict[str, str],
    body: ActivateUserTriggerRequest | None,
) -> dict:
    if not incoming.get("bot_token"):
        raise HTTPException(
            status_code=400,
            detail=f"{service.title()} trigger requires a bot token",
        )
    if service == "slack" and not incoming.get("signing_secret"):
        raise HTTPException(
            status_code=400,
            detail="Slack trigger requires a signing_secret",
        )

    llm_config_id = body.llm_config_id if body else None
    if not llm_config_id:
        try:
            primary_llm = await get_system_llm_config("primary")
            llm_config_id = str(primary_llm["id"])
        except Exception:
            logger.warning("Could not resolve system primary LLM for trigger channel")

    # Credentials are checked before anything is stored.
    return await channel_manager.create_and_activate_channel({
        "channel_type": service,
        "name": f"{service.replace('_', ' ').title()} (auto)",
        "config": incoming,
        "llm_config_id": llm_config_id,
        "user_id": user_id,
    })


@router.post("/{service}/pairing-code", response_model=Pairing)
async def make_pairing_code(
    service: str,
    auth: AuthContext = Depends(require_platform_user_dep),
):
    """Make a new one-time code for the caller's own bot. Whoever sends it to the bot first is its owner then."""
    _require_service(service)
    channel = await trigger_channel_dal.get_by_user_and_type(_require_user_id(auth), service)
    if not channel_manager.is_connected(channel):
        raise HTTPException(status_code=404, detail=f"No trigger channel found for {service}")
    if not await _new_code(channel):
        raise HTTPException(status_code=503, detail="No code could be made right now. Please try again in a moment.")
    return Pairing(**await pairing.state(channel))


@router.delete("/{service}", status_code=204)
async def delete_trigger(
    service: str,
    auth: AuthContext = Depends(require_platform_user_dep),
):
    """Delete all of the caller's own bots for a service (the Telegram webhook is removed first)."""
    _require_service(service)
    user_id = _require_user_id(auth)
    if not await channel_manager.delete_user_channels(user_id, service):
        raise HTTPException(status_code=404, detail=f"No trigger channel found for {service}")


@router.post("/{service}/deactivate", response_model=DeactivateUserTriggerResponse)
async def deactivate_trigger(
    service: str,
    auth: AuthContext = Depends(require_platform_user_dep),
):
    """Deactivate the user's trigger channel for a service."""
    _require_service(service)
    user_id = _require_user_id(auth)

    try:
        existing = await trigger_channel_dal.get_by_user_and_type(user_id, service)
        if not existing:
            raise HTTPException(
                status_code=404,
                detail=f"No trigger channel found for {service}",
            )

        result = await channel_manager.deactivate_channel(existing["id"])

        return DeactivateUserTriggerResponse(
            channel_id=result["id"],
            service=service,
            is_active=False,
        )

    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
