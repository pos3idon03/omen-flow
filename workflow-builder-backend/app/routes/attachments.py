"""Attachment upload, deferred processing, and URL refresh endpoints."""

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from app.dal import storage_dal
from app.dtos.attachment_dto import (
    ProcessAttachmentRequest,
    RefreshUrlRequest,
    RefreshUrlResponse,
    UploadResponse,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.channels.file_processor import (
    process_file,
    process_raw_attachment,
    upload_file_only,
    validate_file,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

_DEFAULT_PDF_OCR_MODE = "markitdown"


async def _resolve_ocr_params(
    pdf_ocr_mode: str,
    workflow_id: str | None,
    agent_id: str | None,
) -> tuple[str, str | None, str | None, str, str]:
    """Resolve effective OCR mode and LLM credentials.

    Returns ``(effective_mode, llm_model, llm_api_key, llm_model_type, llm_api_base)``.
    """
    effective_mode = pdf_ocr_mode
    if workflow_id and pdf_ocr_mode == _DEFAULT_PDF_OCR_MODE:
        try:
            from app.features.workflow.pdf_policy import resolve_pdf_ocr_mode_for_workflow
            effective_mode = await resolve_pdf_ocr_mode_for_workflow(workflow_id)
        except Exception as exc:
            logger.warning(
                "Failed to resolve pdf_ocr_mode for workflow %s, using default: %s",
                workflow_id, exc,
            )

    llm_model: str | None = None
    llm_api_key: str | None = None
    llm_model_type: str = ""
    llm_api_base: str = ""
    if effective_mode == "llm_ocr":
        try:
            from app.features.workflow.pdf_policy import resolve_llm_for_ocr
            resolved = await resolve_llm_for_ocr(workflow_id=workflow_id, agent_id=agent_id)
            if resolved:
                llm_model = resolved.model
                llm_api_key = resolved.api_key
                llm_model_type = resolved.model_type
                llm_api_base = resolved.api_base
            else:
                logger.warning("Could not resolve LLM for OCR; falling back to pymupdf")
                effective_mode = "pymupdf"
        except Exception as exc:
            logger.warning("Failed to resolve LLM for OCR: %s; falling back to pymupdf", exc)
            effective_mode = "pymupdf"

    return effective_mode, llm_model, llm_api_key, llm_model_type, llm_api_base


@router.post("/upload", response_model=UploadResponse)
async def upload_attachment(
    file: UploadFile = File(...),
    pdf_ocr_mode: str = Query(_DEFAULT_PDF_OCR_MODE),
    workflow_id: str | None = Query(None),
    agent_id: str | None = Query(None),
    defer_processing: bool = Query(True),
    ctx: AuthContext = Depends(get_auth_context),
):
    """Upload a file and optionally process it.

    When ``defer_processing`` is ``True`` (default) the file is only
    uploaded to storage and copied to the shared volume.  No OCR, text
    extraction, or documents-reader calls are made -- the response returns
    instantly with minimal metadata.  Processing is deferred to when
    the user sends the message (handled by the execution pipeline).

    When ``defer_processing`` is ``False`` the legacy behaviour is
    preserved: the file is fully processed before responding.
    """
    filename = file.filename or "unnamed"
    content_type = file.content_type or "application/octet-stream"

    file_bytes = await file.read()
    size = len(file_bytes)

    try:
        validate_file(filename, content_type, size)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if defer_processing:
        try:
            attachment = await upload_file_only(file_bytes, filename, content_type)
            return UploadResponse(attachment=attachment)
        except Exception as e:
            logger.error("Attachment upload failed: %s", e)
            raise HTTPException(status_code=500, detail="The file could not be stored.")

    effective_mode, llm_model, llm_api_key, llm_model_type, llm_api_base = (
        await _resolve_ocr_params(pdf_ocr_mode, workflow_id, agent_id)
    )

    try:
        attachment = await process_file(
            file_bytes, filename, content_type,
            pdf_ocr_mode=effective_mode,
            llm_model=llm_model,
            llm_api_key=llm_api_key,
            llm_model_type=llm_model_type,
            llm_api_base=llm_api_base,
        )
        return UploadResponse(attachment=attachment)
    except Exception as e:
        logger.error("Attachment processing failed: %s", e)
        raise HTTPException(status_code=500, detail="The file could not be read.")


@router.post("/process", response_model=UploadResponse)
async def process_attachment(
    body: ProcessAttachmentRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Process a previously uploaded raw attachment.

    Accepts an ``AttachmentPayload`` that was returned by an upload with
    ``defer_processing=true`` and enriches it with extracted text,
    document IDs, etc.
    """
    effective_mode, llm_model, llm_api_key, llm_model_type, llm_api_base = (
        await _resolve_ocr_params(
            body.pdf_ocr_mode,
            body.workflow_id,
            body.agent_id,
        )
    )

    try:
        enriched = await process_raw_attachment(
            body.attachment.model_dump(),
            pdf_ocr_mode=effective_mode,
            llm_model=llm_model,
            llm_api_key=llm_api_key,
            llm_model_type=llm_model_type,
            llm_api_base=llm_api_base,
        )
        from app.dtos.attachment_dto import AttachmentPayload
        return UploadResponse(attachment=AttachmentPayload(**enriched))
    except Exception as e:
        logger.error("Attachment processing failed: %s", e)
        raise HTTPException(status_code=500, detail="The file could not be read.")


@router.post("/refresh-url", response_model=RefreshUrlResponse)
async def refresh_signed_url(body: RefreshUrlRequest):
    """Generate a fresh signed URL for an existing file in storage.

    Accepts either a ``storage_path`` directly or a previously issued
    ``signed_url`` from which the path is extracted.  This allows the
    frontend to recover from expired Supabase JWT tokens without
    re-uploading the file.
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
        fresh_url = await storage_dal.get_signed_url(path)
    except Exception as e:
        logger.error("Failed to refresh signed URL for '%s': %s", path, e)
        raise HTTPException(status_code=502, detail="Failed to generate a new signed URL.")

    if not fresh_url:
        raise HTTPException(status_code=502, detail="Storage returned an empty signed URL.")

    return RefreshUrlResponse(signed_url=fresh_url)
