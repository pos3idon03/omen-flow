"""User trigger management endpoints for chat-frontend.

Allows users to activate/deactivate trigger channels from the
Connected Accounts settings page.
"""

from fastapi import APIRouter, Depends, HTTPException, Request

from app.dal import nango_connection_dal, trigger_channel_dal
from app.dtos.user_trigger_dto import (
    ActivateUserTriggerRequest,
    ActivateUserTriggerResponse,
    DeactivateUserTriggerResponse,
    UserTriggerStatusItem,
    UserTriggerStatusResponse,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_platform_user_dep
from app.features.channels import channel_manager
from app.features.settings.settings_manager import get_system_llm_config
from app.features.channels.nango_trigger_auth import (
    TRIGGER_SERVICE_TO_NANGO,
    get_nango_api_key,
)
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

TRIGGER_ELIGIBLE_SERVICES = ["gmail", "outlook", "telegram", "whatsapp", "google_calendar"]


@router.get("/status", response_model=UserTriggerStatusResponse)
async def get_trigger_status(auth: AuthContext = Depends(require_platform_user_dep)):
    """Return trigger activation status for all eligible services."""
    user_id = auth.user_id

    user_channels = await trigger_channel_dal.list_by_user(user_id)
    channel_by_type = {ch["channel_type"]: ch for ch in user_channels}

    nango_connections = await nango_connection_dal.get_user_connections(user_id)
    connected_tools = {row["source_tool"] for row in nango_connections}

    items: list[UserTriggerStatusItem] = []
    for service in TRIGGER_ELIGIBLE_SERVICES:
        channel = channel_by_type.get(service)
        nango_info = TRIGGER_SERVICE_TO_NANGO.get(service)
        is_connected = False
        if nango_info:
            is_connected = nango_info["source_tool"] in connected_tools
        elif service == "telegram":
            is_connected = True

        items.append(UserTriggerStatusItem(
            service=service,
            is_active=bool(channel and channel.get("is_active")),
            channel_id=channel["id"] if channel else None,
            connected=is_connected,
        ))

    return UserTriggerStatusResponse(triggers=items)


@router.post("/{service}/activate", response_model=ActivateUserTriggerResponse)
async def activate_trigger(
    service: str,
    body: ActivateUserTriggerRequest | None = None,
    auth: AuthContext = Depends(require_platform_user_dep),
):
    """Activate a trigger channel for a service using the user's Nango connection."""
    if service not in TRIGGER_ELIGIBLE_SERVICES:
        raise HTTPException(status_code=400, detail=f"Invalid trigger service: {service}")

    user_id = auth.user_id

    try:
        existing = await trigger_channel_dal.get_by_user_and_type(user_id, service)

        if existing and existing.get("is_active"):
            return ActivateUserTriggerResponse(
                channel_id=existing["id"],
                service=service,
                is_active=True,
            )

        if existing:
            if not existing.get("llm_config_id"):
                try:
                    primary_llm = await get_system_llm_config("primary")
                    await channel_manager.update_channel(
                        existing["id"],
                        {"llm_config_id": str(primary_llm["id"])},
                    )
                except Exception:
                    logger.warning("Could not backfill LLM config for channel %s", existing["id"])
            result = await channel_manager.activate_channel(
                existing["id"], user_id=user_id,
            )
            return ActivateUserTriggerResponse(
                channel_id=result["id"],
                service=service,
                is_active=True,
            )

        config: dict = {}
        if service == "telegram":
            try:
                bot_token = await get_nango_api_key(user_id, "telegram")
            except Exception:
                bot_token = body.bot_token if body else None
            if not bot_token:
                raise HTTPException(
                    status_code=400,
                    detail="Telegram trigger requires a connected Telegram account with a bot token",
                )
            config["bot_token"] = bot_token

        llm_config_id = body.llm_config_id if body else None
        if not llm_config_id:
            try:
                primary_llm = await get_system_llm_config("primary")
                llm_config_id = str(primary_llm["id"])
            except Exception:
                logger.warning("Could not resolve system primary LLM for trigger channel")

        channel_data = {
            "channel_type": service,
            "name": f"{service.replace('_', ' ').title()} (auto)",
            "config": config,
            "llm_config_id": llm_config_id,
            "user_id": user_id,
        }

        channel = await channel_manager.create_channel(channel_data)
        result = await channel_manager.activate_channel(
            channel["id"], user_id=user_id,
        )

        return ActivateUserTriggerResponse(
            channel_id=result["id"],
            service=service,
            is_active=True,
        )

    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/{service}/deactivate", response_model=DeactivateUserTriggerResponse)
async def deactivate_trigger(
    service: str,
    auth: AuthContext = Depends(require_platform_user_dep),
):
    """Deactivate the user's trigger channel for a service."""
    if service not in TRIGGER_ELIGIBLE_SERVICES:
        raise HTTPException(status_code=400, detail=f"Invalid trigger service: {service}")

    user_id = auth.user_id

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
