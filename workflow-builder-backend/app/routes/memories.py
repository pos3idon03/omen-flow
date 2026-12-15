"""Workflow and tool memories endpoints: list, create, update, and delete cross-run memories."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.dal import memory_dal
from app.dtos.memory_dto import (
    CreateMemoryRequest,
    UpdateMemoryRequest,
    WorkflowMemoryResponse,
)
from app.features.auth.dependencies import require_builder_dep
from app.features.workflow.memory_embedding import memory_embedding_model
from app.utils.errors import NoEmbeddingModelError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# Workflow-scoped memory endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/{workflow_id}/memories",
    response_model=list[WorkflowMemoryResponse],
    dependencies=[Depends(require_builder_dep)],
)
async def list_workflow_memories(
    workflow_id: str,
    memory_type: Optional[str] = Query(default=None, description="Filter by memory type"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """List memories for a workflow with optional type filtering."""
    rows = await memory_dal.list_memories(
        workflow_id,
        memory_type=memory_type,
        limit=limit,
        offset=offset,
    )
    return [_to_response(row) for row in rows]


@router.post(
    "/{workflow_id}/memories",
    response_model=WorkflowMemoryResponse,
    status_code=201,
    dependencies=[Depends(require_builder_dep)],
)
async def create_workflow_memory(workflow_id: str, body: CreateMemoryRequest):
    """Manually create a new memory and embed it."""
    embedding = await _embed_content(body.content)

    row_data: dict = {
        "org_id": "default",
        "workflow_id": workflow_id,
        "memory_type": body.memory_type,
        "scope": body.scope,
        "content": body.content,
        "embedding": embedding,
        "source_thread_id": "",
        "source": "human",
        "pinned": body.pinned,
    }
    if body.tool_id:
        row_data["tool_id"] = body.tool_id
        row_data["scope"] = "tool"

    rows = await memory_dal.insert_memories([row_data])
    if rows == 0:
        raise HTTPException(status_code=500, detail="Failed to create memory")

    latest = await memory_dal.list_memories(workflow_id, limit=1, offset=0)
    if not latest:
        raise HTTPException(status_code=500, detail="Memory created but could not be read back")
    return _to_response(latest[0])


@router.patch(
    "/{workflow_id}/memories/{memory_id}",
    response_model=WorkflowMemoryResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def update_workflow_memory(
    workflow_id: str,
    memory_id: str,
    body: UpdateMemoryRequest,
):
    """Update an existing memory. Re-embeds when content changes."""
    updates: dict = {}

    if body.content is not None:
        updates["content"] = body.content
        updates["embedding"] = _embedding_to_str(await _embed_content(body.content))
        updates["source"] = "human"
    if body.memory_type is not None:
        updates["memory_type"] = body.memory_type
    if body.pinned is not None:
        updates["pinned"] = body.pinned

    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    row = await memory_dal.update_memory(memory_id, updates)
    if not row:
        raise HTTPException(status_code=404, detail="Memory not found")
    return _to_response(row)


@router.delete(
    "/{workflow_id}/memories/{memory_id}",
    status_code=204,
    dependencies=[Depends(require_builder_dep)],
)
async def delete_workflow_memory(workflow_id: str, memory_id: str):
    """Delete a single workflow memory."""
    deleted = await memory_dal.delete_memory(memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory not found")


# ---------------------------------------------------------------------------
# Tool-scoped memory endpoints
# ---------------------------------------------------------------------------

tool_memory_router = APIRouter()


@tool_memory_router.get(
    "/{tool_id}/memories",
    response_model=list[WorkflowMemoryResponse],
    dependencies=[Depends(require_builder_dep)],
)
async def list_tool_memories(
    tool_id: str,
    memory_type: Optional[str] = Query(default=None, description="Filter by memory type"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """List memories scoped to a specific tool."""
    rows = await memory_dal.list_tool_memories(
        tool_id,
        memory_type=memory_type,
        limit=limit,
        offset=offset,
    )
    return [_to_response(row) for row in rows]


@tool_memory_router.post(
    "/{tool_id}/memories",
    response_model=WorkflowMemoryResponse,
    status_code=201,
    dependencies=[Depends(require_builder_dep)],
)
async def create_tool_memory(tool_id: str, body: CreateMemoryRequest):
    """Manually create a new tool-scoped memory and embed it."""
    embedding = await _embed_content(body.content)

    rows = await memory_dal.insert_memories([{
        "org_id": "default",
        "tool_id": tool_id,
        "memory_type": body.memory_type,
        "scope": "tool",
        "content": body.content,
        "embedding": embedding,
        "source_thread_id": "",
        "source": "human",
        "pinned": body.pinned,
    }])
    if rows == 0:
        raise HTTPException(status_code=500, detail="Failed to create tool memory")

    latest = await memory_dal.list_tool_memories(tool_id, limit=1, offset=0)
    if not latest:
        raise HTTPException(status_code=500, detail="Tool memory created but could not be read back")
    return _to_response(latest[0])


@tool_memory_router.patch(
    "/{tool_id}/memories/{memory_id}",
    response_model=WorkflowMemoryResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def update_tool_memory(
    tool_id: str,
    memory_id: str,
    body: UpdateMemoryRequest,
):
    """Update an existing tool-scoped memory. Re-embeds when content changes."""
    updates: dict = {}

    if body.content is not None:
        updates["content"] = body.content
        updates["embedding"] = _embedding_to_str(await _embed_content(body.content))
        updates["source"] = "human"
    if body.memory_type is not None:
        updates["memory_type"] = body.memory_type
    if body.pinned is not None:
        updates["pinned"] = body.pinned

    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    row = await memory_dal.update_memory(memory_id, updates)
    if not row:
        raise HTTPException(status_code=404, detail="Memory not found")
    return _to_response(row)


@tool_memory_router.delete(
    "/{tool_id}/memories/{memory_id}",
    status_code=204,
    dependencies=[Depends(require_builder_dep)],
)
async def delete_tool_memory(tool_id: str, memory_id: str):
    """Delete a single tool-scoped memory."""
    deleted = await memory_dal.delete_memory(memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory not found")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _to_response(row: dict) -> WorkflowMemoryResponse:
    wf_id = row.get("workflow_id")
    return WorkflowMemoryResponse(
        id=str(row.get("id", "")),
        workflow_id=str(wf_id) if wf_id else None,
        tool_id=str(row["tool_id"]) if row.get("tool_id") else None,
        memory_type=row.get("memory_type", ""),
        scope=row.get("scope", "workflow"),
        content=row.get("content", ""),
        source_thread_id=row.get("source_thread_id", ""),
        access_count=row.get("access_count", 0),
        pinned=row.get("pinned", False),
        source=row.get("source", "auto"),
        created_at=str(row.get("created_at", "")),
    )


async def _embed_content(content: str) -> list[float]:
    """Generate an embedding for memory content."""
    from app.features.rag.embedding_manager import get_query_embedding

    try:
        model = await memory_embedding_model()
    except NoEmbeddingModelError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return await get_query_embedding(content[:2000], embedding_model=model)


def _embedding_to_str(embedding: list[float]) -> str:
    """Convert a float list embedding to pgvector-compatible string."""
    return f"[{','.join(str(v) for v in embedding)}]"
