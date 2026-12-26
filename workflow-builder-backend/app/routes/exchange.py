"""Workflow and agent exchange (export/import) endpoints."""

import json

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.dtos.exchange_dto import (
    ExportBundleRequest,
    ExportBundleResponse,
    ImportBundleResponse,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.features.exchange import export_service, import_service
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post(
    "/export",
    response_model=ExportBundleResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def export_bundle(request: ExportBundleRequest):
    """Export selected workflows and/or agents as a portable JSON bundle."""
    try:
        bundle, _warnings = await export_service.export_bundle(
            workflow_ids=[str(wid) for wid in request.workflow_ids],
            agent_ids=[str(aid) for aid in request.agent_ids],
            source_instance=request.source_instance,
        )
        return bundle
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post(
    "/import",
    response_model=ImportBundleResponse,
)
async def import_bundle(file: UploadFile = File(...), ctx: AuthContext = Depends(require_builder_dep)):
    """Import workflows and/or agents from an uploaded JSON bundle file."""
    if file.content_type and file.content_type not in (
        "application/json",
        "text/json",
        "application/octet-stream",
    ):
        raise HTTPException(
            status_code=400,
            detail=f"Expected JSON file, got '{file.content_type}'",
        )

    raw_bytes = await file.read()
    if len(raw_bytes) > import_service.MAX_BUNDLE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Bundle exceeds maximum size of {import_service.MAX_BUNDLE_SIZE_BYTES // (1024 * 1024)} MB",
        )

    try:
        raw = json.loads(raw_bytes)
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON: {e}")

    try:
        result = await import_service.import_bundle(raw, ctx.author)
        return result
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
