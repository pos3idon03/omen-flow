"""Endpoints for exporting chat content to document formats."""

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.export_dto import (
    ExportConversationRequest,
    ExportMessageRequest,
    ExportResponse,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.export.export_service import (
    assemble_conversation_markdown,
    export_and_upload,
)
from app.routes.refusal import Refusal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post("/message", response_model=ExportResponse)
async def export_message(body: ExportMessageRequest, ctx: AuthContext = Depends(get_auth_context)):
    """Export a single markdown message to a document format."""
    try:
        result = await export_and_upload(
            markdown=body.markdown,
            fmt=body.format,
            filename=body.filename,
            ctx=ctx,
        )
        return ExportResponse(**result)
    except WorkflowBuilderError as exc:
        raise Refusal(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        logger.error("Export message failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/conversation", response_model=ExportResponse)
async def export_conversation(body: ExportConversationRequest, ctx: AuthContext = Depends(get_auth_context)):
    """Export a full conversation to a document format."""
    try:
        combined = assemble_conversation_markdown(
            [m.model_dump() for m in body.messages],
        )
        if not combined.strip():
            raise ValueError("Conversation contains no exportable content")

        result = await export_and_upload(
            markdown=combined,
            fmt=body.format,
            filename=body.filename,
            ctx=ctx,
        )
        return ExportResponse(**result)
    except WorkflowBuilderError as exc:
        raise Refusal(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        logger.error("Export conversation failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail=str(exc))
