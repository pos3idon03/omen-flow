"""Node CRUD endpoints within a workflow."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.dal import node_dal
from app.dtos.edge_dto import EdgeResponse
from app.dtos.node_dto import (
    CreateNodeRequest,
    CreateNodeResponse,
    UpdateNodeRequest,
    UpdateNodePositionRequest,
    NodeResponse,
    NodeListResponse,
    TestNodeRequest,
)
from app.features.approvals.approval_settings import validate_approval_settings
from app.features.templates.placement import validate_artifacts
from app.features.rag.conversation_stores import check_connection
from app.features.workflow import workflow_manager
from app.features.workflow.llm_provider import validate_model_address
from app.features.workflow.node_tester import run_agent_node_test_stream
from app.features.workflow.workflow_executor import invalidate_compiled_cache
from app.models.prompt import prompt_of
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post(
    "/{workflow_id}/nodes",
    response_model=CreateNodeResponse,
    status_code=201,
    dependencies=[Depends(require_builder_dep)],
)
async def create_node(workflow_id: str, request: CreateNodeRequest):
    """Create a node in the workflow graph."""
    try:
        prompt_of(request.config)
        await validate_approval_settings(request.config)
        await validate_artifacts(request.config)
        await check_connection(request.config)
        await validate_model_address(request.config)
        result = await workflow_manager.add_node(
            workflow_id=workflow_id,
            node_type=request.node_type,
            name=request.name,
            description=request.description,
            config=request.config,
            department_id=request.department_id,
        )
        invalidate_compiled_cache(workflow_id)
        return CreateNodeResponse(
            node=_to_response(result, workflow_id),
            auto_created_nodes=result.get("auto_created_nodes", []),
            auto_created_edges=[
                _to_edge_response(e, workflow_id)
                for e in result.get("auto_created_edges", [])
            ],
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_edge_response(edge: dict[str, Any], workflow_id: str) -> EdgeResponse:
    return EdgeResponse(
        id=edge["id"],
        workflow_id=workflow_id,
        source_id=edge["source_id"],
        target_id=edge["target_id"],
        condition=edge.get("condition"),
    )


@router.get("/{workflow_id}/nodes", response_model=NodeListResponse)
async def list_nodes(workflow_id: str):
    """List all nodes belonging to a workflow."""
    try:
        await workflow_manager.get_workflow(workflow_id)
        nodes = await node_dal.list_nodes_by_workflow(workflow_id)
        return NodeListResponse(
            nodes=[_to_response(n, workflow_id) for n in nodes],
            total=len(nodes),
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put(
    "/{workflow_id}/nodes/{node_id}",
    response_model=NodeResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def update_node(workflow_id: str, node_id: str, request: UpdateNodeRequest):
    """Update a node's name, description, or configuration."""
    try:
        updates = request.model_dump(exclude_none=True)
        config = updates.get("config") or {}
        prompt_of(config)
        await validate_approval_settings(config)
        await validate_artifacts(config)
        await check_connection(config)
        await validate_model_address(config)
        node = await workflow_manager.update_node(node_id, updates)
        invalidate_compiled_cache(workflow_id)
        return _to_response(node, workflow_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.patch(
    "/{workflow_id}/nodes/{node_id}/position",
    response_model=NodeResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def update_node_position(
    workflow_id: str, node_id: str, request: UpdateNodePositionRequest
):
    """Update the canvas position of a node."""
    try:
        node = await workflow_manager.update_node_position(node_id, request.x, request.y)
        return _to_response(node, workflow_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete(
    "/{workflow_id}/nodes/{node_id}",
    status_code=204,
    dependencies=[Depends(require_builder_dep)],
)
async def delete_node(workflow_id: str, node_id: str):
    """Delete a node and its connected edges."""
    try:
        await workflow_manager.delete_node(node_id)
        invalidate_compiled_cache(workflow_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/{workflow_id}/nodes/{node_id}/test/stream")
async def test_node_stream(
    workflow_id: str, node_id: str, request: TestNodeRequest, ctx: AuthContext = Depends(require_builder_dep),
):
    """Stream agent node test output as server-sent events."""
    try:
        attachments = [a.model_dump() for a in request.attachments] if request.attachments else None
        stream = run_agent_node_test_stream(
            node_id=node_id,
            message=request.message,
            attachments=attachments,
            requester_user_id=ctx.user_id,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_response(node: dict, workflow_id: str) -> NodeResponse:
    return NodeResponse(
        id=node["id"],
        workflow_id=workflow_id,
        node_type=node.get("node_type", ""),
        name=node.get("name", ""),
        description=node.get("description", ""),
        config=node.get("config", {}),
        department_id=node.get("department_id"),
    )
