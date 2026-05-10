"""Edge CRUD endpoints within a workflow."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.features.auth.dependencies import require_builder_dep
from app.dal import edge_dal
from app.dtos.edge_dto import (
    CreateEdgeRequest,
    CreateEdgeResponse,
    EdgeResponse,
    EdgeListResponse,
)
from app.features.workflow import workflow_manager
from app.features.workflow.workflow_executor import invalidate_compiled_cache
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post(
    "/{workflow_id}/edges",
    response_model=CreateEdgeResponse,
    status_code=201,
    dependencies=[Depends(require_builder_dep)],
)
async def create_edge(workflow_id: str, request: CreateEdgeRequest):
    """Create an edge between two nodes, auto-creating bridge nodes if needed."""
    try:
        result = await workflow_manager.add_edge(
            workflow_id=workflow_id,
            source_id=str(request.source_id),
            target_id=str(request.target_id),
            condition=request.condition,
            source_handle=request.source_handle,
            target_handle=request.target_handle,
        )
        invalidate_compiled_cache(workflow_id)
        return _to_create_response(result, workflow_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/{workflow_id}/edges", response_model=EdgeListResponse)
async def list_edges(workflow_id: str):
    """List all edges in a workflow."""
    try:
        await workflow_manager.get_workflow(workflow_id)
        edges = await edge_dal.list_edges_by_workflow(workflow_id)
        return EdgeListResponse(
            edges=[_to_edge_response(e, workflow_id) for e in edges],
            total=len(edges),
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete(
    "/{workflow_id}/edges/{edge_id}",
    status_code=204,
    dependencies=[Depends(require_builder_dep)],
)
async def delete_edge(workflow_id: str, edge_id: str):
    """Delete an edge from the workflow graph."""
    try:
        await workflow_manager.delete_edge(edge_id)
        invalidate_compiled_cache(workflow_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_edge_response(edge: dict[str, Any], workflow_id: str) -> EdgeResponse:
    return EdgeResponse(
        id=edge["id"],
        workflow_id=workflow_id,
        source_id=edge["source_id"],
        target_id=edge["target_id"],
        condition=edge.get("condition"),
        source_handle=edge.get("source_handle"),
        target_handle=edge.get("target_handle"),
    )


def _to_create_response(
    result: dict[str, Any], workflow_id: str,
) -> CreateEdgeResponse:
    return CreateEdgeResponse(
        primary_edge=_to_edge_response(result["primary_edge"], workflow_id),
        auto_created_nodes=result.get("auto_created_nodes", []),
        auto_created_edges=[
            _to_edge_response(e, workflow_id)
            for e in result.get("auto_created_edges", [])
        ],
    )
