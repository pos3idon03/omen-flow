"""Endpoint for the Tool Playground (interactive CoT tool testing)."""

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.tool_playground_dto import (
    PlaygroundRequest,
    PlaygroundResponse,
    PlaygroundStep,
)
from app.features.auth import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.features.tools.tool_playground import run_playground
from app.utils.errors import WorkflowBuilderError, text_for_people
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post(
    "/{tool_id}/playground",
    response_model=PlaygroundResponse,
)
async def playground_endpoint(
    tool_id: str,
    request: PlaygroundRequest,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Run a playground session: LLM plans and executes MCP tool calls."""
    try:
        attachments = (
            [a.model_dump() for a in request.attachments]
            if request.attachments
            else None
        )
        result = await run_playground(
            tool_id, request.prompt,
            attachments=attachments, user_id=ctx.user_id or "",
        )
        return PlaygroundResponse(
            thinking=result["thinking"],
            steps=[PlaygroundStep(**s) for s in result["steps"]],
            final_answer=result["final_answer"],
            success=result["success"],
            error=result.get("error"),
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        logger.error("Playground failed for tool %s: %s", tool_id, type(e).__name__)
        raise HTTPException(status_code=500, detail=text_for_people(e))
