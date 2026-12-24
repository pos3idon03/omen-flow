"""System settings endpoints."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.settings_dto import (
    DraftSoulRequest,
    DraftSoulResponse,
    SystemSettingsResponse,
    UpdateSystemSettingsRequest,
)
from app.features.auth.dependencies import require_builder_dep
from app.features.settings import settings_manager, soul_agent
from app.features.workflow.soul_context import clear_soul_cache
from app.features.workflow.soul_rag import rebuild_soul_embeddings
from app.utils.errors import WorkflowBuilderError, text_for_people
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs

logger = get_logger(__name__)
router = APIRouter()

# These settings are the same for everybody, so only a Builder changes them.
_BUILDER = [Depends(require_builder_dep)]


@router.get("", response_model=SystemSettingsResponse)
async def get_settings():
    """Return the current system settings, creating a default row if needed."""
    try:
        row = await settings_manager.get_system_settings()
        if not row:
            row = await settings_manager.update_system_settings({})
        return SystemSettingsResponse(**row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put("", response_model=SystemSettingsResponse, dependencies=_BUILDER)
async def update_settings(request: UpdateSystemSettingsRequest):
    """Create or update system settings. Null takes a model out, and leaves any other field as it is."""
    try:
        updates = {
            k: v
            for k, v in request.model_dump(exclude_unset=True).items()
            if v is not None or k.endswith("_config_id")
        }
        row = await settings_manager.update_system_settings(updates)

        if any(k in updates for k in settings_manager.SOUL_SECTIONS):
            clear_soul_cache()
            asyncio.create_task(_rebuild_soul_embeddings_safe())

        return SystemSettingsResponse(**row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/soul/draft", response_model=DraftSoulResponse, dependencies=_BUILDER)
async def draft_soul(request: DraftSoulRequest):
    """A question of the Soul Agent, or texts for the person to approve and then save. Nothing is saved here."""
    try:
        say, fields = await soul_agent.answer(
            [message.model_dump() for message in request.messages], request.fields.model_dump(), request.proposed,
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=text_for_people(e)) from None
    except Exception as e:
        logger.error("Soul Agent failed: %s", name_for_logs(e))
        raise HTTPException(status_code=500, detail=text_for_people(e)) from None
    return DraftSoulResponse(say=say, fields=fields)


async def _rebuild_soul_embeddings_safe() -> None:
    """Fire-and-forget wrapper for SOUL re-embedding."""
    try:
        count = await rebuild_soul_embeddings()
        logger.info("SOUL embeddings rebuilt: %d chunks stored", count)
    except Exception as exc:
        logger.warning("SOUL embedding rebuild failed (non-fatal): %s", exc)
