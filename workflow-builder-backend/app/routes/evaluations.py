"""Agent trust evaluation endpoints."""

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.evaluation_dto import EvaluationDimension, EvaluationResponse
from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.evaluation import evaluation_manager
from app.routes.refusal import Refusal
from app.utils.errors import ConversationNotFoundError, OwnerUnknownError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get("/{thread_id}", response_model=EvaluationResponse)
async def get_evaluation(thread_id: str, ctx: AuthContext = Depends(get_auth_context)):
    """Return agent-trust evaluation scores for a thread."""
    try:
        await ownership.require(thread_id, ctx)
        row = await evaluation_manager.get_evaluation(thread_id)
    except ConversationNotFoundError:
        row = None
    except OwnerUnknownError as exc:
        raise Refusal(exc)
    except Exception as exc:
        logger.error("Failed to fetch evaluation for thread %s: %s", thread_id, exc)
        raise HTTPException(status_code=500, detail="Failed to fetch evaluation")

    if row is None:
        raise HTTPException(status_code=404, detail="No evaluation found for this thread")

    dims_raw = row.get("dimensions") or []
    dimensions = [
        EvaluationDimension(
            name=d.get("name", ""),
            score=float(d.get("score", 0.0)),
            explanation=d.get("explanation", ""),
        )
        for d in dims_raw
    ]

    return EvaluationResponse(
        thread_id=row["thread_id"],
        trace_id=row.get("trace_id"),
        overall_score=float(row["overall_score"]) if row.get("overall_score") is not None else None,
        dimensions=dimensions,
        path_taken=row.get("path_taken") or [],
        status=row.get("status", "pending"),
    )
