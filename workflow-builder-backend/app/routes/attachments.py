"""Attachment upload and URL refresh endpoints."""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.dal import storage_dal
from app.dtos.attachment_dto import (
    RefreshUrlRequest,
    RefreshUrlResponse,
    UploadResponse,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.channels.file_processor import upload_file_only, validate_file
from app.features.shared_files import whose
from app.routes.refusal import Refusal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post("/upload", response_model=UploadResponse)
async def upload_attachment(
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(get_auth_context),
):
    """Store a file for a message that is sent later. It belongs to the caller.

    It is read when the run starts that the message begins (see
    ``file_processor.process_raw_attachment``), so this answers at once.
    """
    filename = file.filename or "unnamed"
    content_type = file.content_type or "application/octet-stream"

    file_bytes = await file.read()

    try:
        validate_file(filename, content_type, len(file_bytes))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        attachment = await upload_file_only(
            file_bytes, filename, content_type, folder=whose.folder_of_person(ctx.user_id),
        )
        return UploadResponse(attachment=attachment)
    except WorkflowBuilderError as e:
        raise Refusal(e)
    except Exception as e:
        logger.error("Attachment upload failed: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="The file could not be stored.")


@router.post("/refresh-url", response_model=RefreshUrlResponse)
async def refresh_signed_url(
    body: RefreshUrlRequest, ctx: AuthContext = Depends(get_auth_context),
):
    """Generate a fresh signed URL for an existing file in storage.

    Accepts either a ``storage_path`` directly or a previously issued
    ``signed_url`` from which the path is extracted.  This allows the
    frontend to recover from expired links without re-uploading the
    file.  A file that the caller may not read does not
    exist for them (see ``shared_files.whose``).
    """
    path = body.storage_path
    if not path and body.signed_url:
        path = storage_dal.extract_storage_path_from_signed_url(body.signed_url)
    if not path:
        raise HTTPException(
            status_code=400,
            detail="Provide either storage_path or a valid signed_url.",
        )
    try:
        await whose.require(path, ctx)
    except WorkflowBuilderError as e:
        raise Refusal(e)

    try:
        fresh_url = await storage_dal.get_signed_url(path)
    except WorkflowBuilderError as e:
        raise Refusal(e)
    except Exception as e:
        logger.error("Failed to refresh a signed URL: %s", type(e).__name__)
        raise HTTPException(status_code=502, detail="Failed to generate a new signed URL.")

    if not fresh_url:
        raise HTTPException(status_code=502, detail="Storage returned an empty signed URL.")

    return RefreshUrlResponse(signed_url=storage_dal.for_browser(fresh_url))
