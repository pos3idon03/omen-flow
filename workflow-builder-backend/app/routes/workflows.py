"""Workflow CRUD endpoints."""

from fastapi import APIRouter, Depends, HTTPException

from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context, require_builder_dep
from app.dal import schedule_dal
from app.dtos.workflow_dto import (
    CreateWorkflowRequest,
    LatestRunResponse,
    UpdateWorkflowRequest,
    UpdateGuardrailsRequest,
    WorkflowSummaryResponse,
    WorkflowDetailResponse,
    WorkflowManifestResponse,
)
from app.features.workflow import dialog_runs, workflow_manager
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post(
    "",
    response_model=WorkflowSummaryResponse,
    status_code=201,
    dependencies=[Depends(require_builder_dep)],
)
async def create_workflow(request: CreateWorkflowRequest):
    """Create a new workflow with name and description."""
    try:
        wf = await workflow_manager.create_workflow(request.name, request.description)
        return _to_summary(wf)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("", response_model=list[WorkflowSummaryResponse])
async def list_workflows(limit: int = 50, offset: int = 0):
    """List all workflow summaries visible to the current user."""
    try:
        workflows = await workflow_manager.list_workflows(limit=limit, offset=offset)
        wf_ids = [str(wf["id"]) for wf in workflows]
        schedules = await schedule_dal.get_schedules_for_workflows(wf_ids)
        sched_map = {str(s["workflow_id"]): s for s in schedules}
        return [
            _to_summary(wf, schedule=sched_map.get(str(wf["id"])))
            for wf in workflows
        ]
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/{workflow_id}/my-latest-run", response_model=LatestRunResponse | None)
async def get_my_latest_run(workflow_id: str, ctx: AuthContext = Depends(get_auth_context)):
    """The run that the caller has started last from the dialog of this workflow, or null. Never one of somebody else."""
    if not ctx.can_run_workflow(workflow_id):
        raise HTTPException(status_code=403, detail="Not allowed to run this workflow")
    return await dialog_runs.latest_run(ctx.user_id, workflow_id)


@router.get("/{workflow_id}", response_model=WorkflowDetailResponse)
async def get_workflow(workflow_id: str):
    """Return full workflow detail including nodes, edges, and state."""
    try:
        wf = await workflow_manager.get_workflow(workflow_id)
        manifest = await workflow_manager.get_manifest(workflow_id)
        return WorkflowDetailResponse(
            id=wf["id"],
            name=wf.get("name", ""),
            description=wf.get("description", ""),
            nodes=manifest.get("nodes", []),
            edges=manifest.get("edges", []),
            state=wf.get("state", {}),
            memory=wf.get("memory", {}),
            created_at=wf["created_at"],
            updated_at=wf.get("updated_at"),
            pii_guard_config=wf.get("pii_guard_config"),
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put(
    "/{workflow_id}",
    response_model=WorkflowSummaryResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def update_workflow(workflow_id: str, request: UpdateWorkflowRequest):
    """Update workflow name, description, or configuration."""
    try:
        updates = request.model_dump(exclude_none=True)
        wf = await workflow_manager.update_workflow(workflow_id, updates)
        return _to_summary(wf)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete(
    "/{workflow_id}",
    status_code=204,
    dependencies=[Depends(require_builder_dep)],
)
async def delete_workflow(workflow_id: str):
    """Delete a workflow and all its child resources."""
    try:
        await workflow_manager.delete_workflow(workflow_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.patch(
    "/{workflow_id}/guardrails",
    response_model=WorkflowSummaryResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def update_guardrails(workflow_id: str, request: UpdateGuardrailsRequest):
    """Update PII guardrail configuration for a workflow."""
    try:
        existing = await workflow_manager.get_workflow(workflow_id)
        current_config = existing.get("pii_guard_config") or {}
        patch = request.model_dump(exclude_none=True)
        merged = {**current_config, **patch}
        wf = await workflow_manager.update_workflow(
            workflow_id, {"pii_guard_config": merged},
        )
        return _to_summary(wf)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/{workflow_id}/manifest", response_model=WorkflowManifestResponse)
async def get_workflow_manifest(workflow_id: str):
    """Export the full workflow configuration as a manifest."""
    try:
        manifest = await workflow_manager.get_manifest(workflow_id)
        return WorkflowManifestResponse(**manifest)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_summary(wf: dict, schedule: dict | None = None) -> WorkflowSummaryResponse:
    return WorkflowSummaryResponse(
        id=wf["id"],
        name=wf.get("name", ""),
        description=wf.get("description", ""),
        created_at=wf["created_at"],
        updated_at=wf.get("updated_at"),
        node_count=wf.get("node_count", 0),
        edge_count=wf.get("edge_count", 0),
        triggers=wf.get("triggers", []),
        pii_guard_config=wf.get("pii_guard_config"),
        schedule_config=schedule,
    )
