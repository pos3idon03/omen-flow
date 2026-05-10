"""Workflow schedule endpoints."""

from fastapi import APIRouter, Depends, HTTPException

from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.dtos.schedule_dto import UpsertScheduleRequest, ScheduleResponse
from app.features.scheduler import scheduler
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.put(
    "/{workflow_id}/schedule",
    response_model=ScheduleResponse,
    status_code=200,
)
async def upsert_schedule(
    workflow_id: str,
    request: UpsertScheduleRequest,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Create or update the recurring schedule for a workflow."""
    try:
        return await scheduler.upsert_schedule(
            workflow_id, request, created_by=ctx.user_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error("Failed to upsert schedule: %s", e)
        raise HTTPException(status_code=500, detail="Failed to save schedule")


@router.get(
    "/{workflow_id}/schedule",
    response_model=ScheduleResponse,
)
async def get_schedule(workflow_id: str):
    """Return the schedule configuration for a workflow."""
    result = await scheduler.get_schedule(workflow_id)
    if not result:
        raise HTTPException(status_code=404, detail="No schedule found for this workflow")
    return result


@router.delete(
    "/{workflow_id}/schedule",
    status_code=204,
    dependencies=[Depends(require_builder_dep)],
)
async def delete_schedule(workflow_id: str):
    """Delete the recurring schedule for a workflow."""
    deleted = await scheduler.delete_schedule(workflow_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="No schedule found for this workflow")
