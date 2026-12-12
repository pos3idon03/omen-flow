"""User trigger management endpoints for chat-frontend.

Allows users to activate/deactivate trigger channels from the
Connected Accounts settings page.
"""

from fastapi import APIRouter, Depends, HTTPException, Request

from app.dal import trigger_channel_dal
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
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

TRIGGER_ELIGIBLE_SERVICES = ["telegram"]


@router.get("/status", response_model=UserTriggerStatusResponse)
async def get_trigger_status(auth: AuthContext = Depends(require_platform_user_dep)):
    """Return trigger activation status for all eligible services."""
    user_id = auth.user_id

    user_channels = await trigger_channel_dal.list_by_user(user_id)
    channel_by_type = {ch["channel_type"]: ch for ch in user_channels}

    items: list[UserTriggerStatusItem] = []
    for service in TRIGGER_ELIGIBLE_SERVICES:
        channel = channel_by_type.get(service)
        items.append(UserTriggerStatusItem(
            service=service,
            is_active=bool(channel and channel.get("is_active")),
            channel_id=channel["id"] if channel else None,
            connected=True,
        ))

    return UserTriggerStatusResponse(triggers=items)


@router.post("/{service}/activate", response_model=ActivateUserTriggerResponse)
async def activate_trigger(
    service: str,
    body: ActivateUserTriggerRequest | None = None,
    auth: AuthContext = Depends(require_platform_user_dep),
):
    """Activate a trigger channel for a service using the bot token from the request."""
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
            bot_token = body.bot_token if body else None
            if not bot_token:
                raise HTTPException(
                    status_code=400,
                    detail="Telegram trigger requires a bot token",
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
