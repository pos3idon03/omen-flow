"""System settings endpoints."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.settings_dto import (
    SystemSettingsResponse,
    UpdateSystemSettingsRequest,
)
from app.features.auth.dependencies import require_builder_dep
from app.features.settings import settings_manager
from app.features.workflow.soul_context import clear_soul_cache
from app.features.workflow.soul_rag import rebuild_soul_embeddings, _SOUL_FIELDS
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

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
    """Create or update system settings."""
    try:
        updates = {
            k: v
            for k, v in request.model_dump().items()
            if v is not None
        }
        row = await settings_manager.update_system_settings(updates)

        if any(k in updates for k in _SOUL_FIELDS):
            clear_soul_cache()
            asyncio.create_task(_rebuild_soul_embeddings_safe())

        return SystemSettingsResponse(**row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


async def _rebuild_soul_embeddings_safe() -> None:
    """Fire-and-forget wrapper for SOUL re-embedding."""
    try:
        count = await rebuild_soul_embeddings()
        logger.info("SOUL embeddings rebuilt: %d chunks stored", count)
    except Exception as exc:
        logger.warning("SOUL embedding rebuild failed (non-fatal): %s", exc)
