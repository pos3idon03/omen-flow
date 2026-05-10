"""Endpoint for the Tool Playground (interactive CoT tool testing)."""

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.tool_playground_dto import (
    PlaygroundRequest,
    PlaygroundResponse,
    PlaygroundStep,
)
from app.features.auth import AuthContext, get_auth_context
from app.features.tools.tool_playground import run_playground
from app.utils.errors import ToolNotFoundError, WorkflowBuilderError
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
    ctx: AuthContext = Depends(get_auth_context),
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
            user_id=ctx.user_id,
            attachments=attachments,
        )
        return PlaygroundResponse(
            thinking=result["thinking"],
            steps=[PlaygroundStep(**s) for s in result["steps"]],
            final_answer=result["final_answer"],
            success=result["success"],
            error=result.get("error"),
        )
    except ToolNotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        logger.error("Playground failed for tool %s: %s", tool_id, e)
        raise HTTPException(
            status_code=500,
            detail=f"Playground execution failed: {e}",
        )
