"""Job position management endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional

from app.features.auth.dependencies import require_builder_dep
from app.features.job_positions import job_position_manager
from app.dtos.job_position_dto import (
    AgentSummary,
    AllocateAgentsRequest,
    AllocateWorkflowsRequest,
    AllocatedAgentsResponse,
    AllocatedWorkflowsResponse,
    CreateJobPositionRequest,
    JobPositionListResponse,
    JobPositionResponse,
    UpdateJobPositionRequest,
    WorkflowSummary,
)
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

# Job positions are the same for everybody, so only a Builder changes them.
_BUILDER = [Depends(require_builder_dep)]


@router.post("", response_model=JobPositionResponse, status_code=201, dependencies=_BUILDER)
async def create_job_position(request: CreateJobPositionRequest):
    """Create a new job position."""
    try:
        row = await job_position_manager.create_job_position(
            name=request.name,
            description=request.description,
            department_id=request.department_id,
            icon=request.icon,
            icon_color=request.icon_color,
        )
        enriched = await job_position_manager._enrich_single(row)
        return _to_response(enriched)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("", response_model=JobPositionListResponse)
async def list_job_positions(
    department_id: Optional[str] = Query(None),
):
    """List all job positions with allocated resources."""
    try:
        rows = await job_position_manager.list_job_positions_enriched(
            department_id=department_id,
        )
        return JobPositionListResponse(
            job_positions=[_to_response(r) for r in rows],
            total=len(rows),
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/{position_id}", response_model=JobPositionResponse)
async def get_job_position(position_id: str):
    """Return a job position with its workflows and agents."""
    try:
        row = await job_position_manager.get_job_position_enriched(position_id)
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put("/{position_id}", response_model=JobPositionResponse, dependencies=_BUILDER)
async def update_job_position(position_id: str, request: UpdateJobPositionRequest):
    """Update a job position's name, description, or department."""
    try:
        updates = {k: v for k, v in request.model_dump(exclude_none=True).items()}
        row = await job_position_manager.update_job_position(position_id, updates)
        enriched = await job_position_manager._enrich_single(row)
        return _to_response(enriched)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{position_id}", status_code=204, dependencies=_BUILDER)
async def delete_job_position(position_id: str):
    """Delete a job position."""
    try:
        await job_position_manager.delete_job_position(position_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put("/{position_id}/workflows", response_model=AllocatedWorkflowsResponse, dependencies=_BUILDER)
async def set_position_workflows(
    position_id: str,
    request: AllocateWorkflowsRequest,
):
    """Replace the workflows allocated to a job position."""
    try:
        summaries = await job_position_manager.set_workflows(
            position_id, request.workflow_ids,
        )
        return AllocatedWorkflowsResponse(
            workflows=[WorkflowSummary(**s) for s in summaries],
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put("/{position_id}/agents", response_model=AllocatedAgentsResponse, dependencies=_BUILDER)
async def set_position_agents(
    position_id: str,
    request: AllocateAgentsRequest,
):
    """Replace the agents allocated to a job position."""
    try:
        summaries = await job_position_manager.set_agents(
            position_id, request.agent_ids,
        )
        return AllocatedAgentsResponse(
            agents=[AgentSummary(**s) for s in summaries],
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_response(row: dict) -> JobPositionResponse:
    return JobPositionResponse(
        id=row["id"],
        name=row.get("name", ""),
        description=row.get("description", ""),
        icon=row.get("icon", "Briefcase"),
        icon_color=row.get("icon_color", "bg-slate-500"),
        department_id=row.get("department_id"),
        department_name=row.get("department_name"),
        workflows=[WorkflowSummary(**w) for w in row.get("workflows", [])],
        agents=[AgentSummary(**a) for a in row.get("agents", [])],
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )
