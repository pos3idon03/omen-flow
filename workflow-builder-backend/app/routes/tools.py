"""Tool management endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException

from app.dal import tool_dal
from app.dtos.tool_dto import (
    CreateToolRequest,
    UpdateToolRequest,
    ToolResponse,
    ToolListResponse,
    TestToolRequest,
    TestToolResponse,
)
from app.features.auth import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.features.tools.tool_tester import test_tool_connection
from app.features.versioning import version_service
from app.utils.errors import WorkflowBuilderError, ToolNotFoundError
from app.utils.logger import get_logger
from app.utils.url_validator import check_service_url

logger = get_logger(__name__)
router = APIRouter()

_NO_AUTH_METHOD = "api_key_query"  # what a row without one counts as


def _ensure_key_stays(existing: dict, url: str, api_key: str | None) -> None:
    """Refuse a new address for a saved key, unless an ``api_key`` is sent too, or ``""`` to remove it."""
    if not existing.get("api_key") or _address(url) == _address(existing.get("url")):
        return
    if api_key != "" and not (api_key or "").strip():
        raise WorkflowBuilderError(
            "The URL was changed, so the saved API key was not used for it. Please enter the API key for the new one.",
            status_code=422,
        )


def _ensure_server_stays(existing: dict, updates: dict) -> None:
    """Refuse what would lead the key of a built-in tool elsewhere, or make a built-in tool of another one or the reverse."""
    old, new = existing.get("source_tool") or "", updates.get("source_tool", existing.get("source_tool")) or ""
    refused = new != old and (old in BUILTIN_BY_SOURCE or new in BUILTIN_BY_SOURCE)
    if old in BUILTIN_BY_SOURCE and not _address(existing.get("url")):
        auth_method = existing.get("auth_method") or _NO_AUTH_METHOD
        refused |= bool(_address(updates.get("url"))) or updates.get("auth_method", auth_method) != auth_method
    if refused:
        raise WorkflowBuilderError(
            "The address, the source and the authentication of a built-in tool cannot be changed, "
            "and another tool cannot become a built-in one.",
            status_code=422,
        )


def _address(url: str | None) -> str:
    return (url or "").strip().rstrip("/")


@router.post("", response_model=ToolResponse, status_code=201)
async def create_tool(
    request: CreateToolRequest,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Register a new MCP or external tool integration."""
    try:
        if request.url:
            if request.source_tool in BUILTIN_BY_SOURCE:
                raise WorkflowBuilderError("A built-in tool cannot have an address of its own.", status_code=422)
            check_service_url(request.url)
        data = {
            "id": str(uuid.uuid4()),
            "name": request.name,
            "description": request.description,
            "instructions": request.instructions,
            "source_tool": request.source_tool,
            "url": request.url,
            "api_key": request.api_key or "",
            "transport": request.transport.value,
            "tool_type": request.tool_type.value,
            "auth_method": request.auth_method.value,
            "deep_agents": request.deep_agents,
        }
        row = await tool_dal.create_tool(data)
        await version_service.snapshot_tool(
            row["id"], row, ctx.user_id, "Initial version",
        )
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("", response_model=ToolListResponse)
async def list_tools():
    """List all registered tool integrations."""
    rows = await tool_dal.list_tools()
    return ToolListResponse(tools=[_to_response(r) for r in rows], total=len(rows))


@router.put("/{tool_id}", response_model=ToolResponse)
async def update_tool(
    tool_id: str,
    request: UpdateToolRequest,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Update a tool's name, URL, or configuration."""
    try:
        updates = {k: v for k, v in request.model_dump(exclude_none=True).items()}
        if "transport" in updates:
            updates["transport"] = updates["transport"].value
        if "tool_type" in updates:
            updates["tool_type"] = updates["tool_type"].value
        if "auth_method" in updates:
            updates["auth_method"] = updates["auth_method"].value
        if updates.get("url"):
            check_service_url(updates["url"])
        existing = await tool_dal.get_tool(tool_id)
        if not existing:
            raise ToolNotFoundError(tool_id)
        _ensure_server_stays(existing, updates)
        if "url" in updates:
            _ensure_key_stays(existing, updates["url"], updates.get("api_key"))
        row = await tool_dal.update_tool(tool_id, updates)
        if not row:
            raise ToolNotFoundError(tool_id)
        await version_service.snapshot_tool(
            tool_id, row, ctx.user_id, request.change_summary or "",
        )
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/{tool_id}/test", response_model=TestToolResponse)
async def test_tool(
    tool_id: str,
    request: TestToolRequest | None = None,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Test connectivity for a tool integration."""
    try:
        api_key = request.api_key if request else None
        result = await test_tool_connection(tool_id, api_key)
        return TestToolResponse(**result)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{tool_id}", status_code=204)
async def delete_tool(
    tool_id: str,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Delete a tool integration."""
    try:
        tool = await tool_dal.get_tool(tool_id)
        if not tool:
            raise ToolNotFoundError(tool_id)
        if tool.get("source_tool"):
            raise HTTPException(
                status_code=400,
                detail="Built-in tools cannot be deleted",
            )
        deleted = await tool_dal.delete_tool(tool_id)
        if not deleted:
            raise ToolNotFoundError(tool_id)
        await version_service.delete_entity_history(
            version_service.ENTITY_TOOL, tool_id, ctx.user_id,
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_response(row: dict) -> ToolResponse:
    tool_type = row.get("tool_type", "mcp")
    if tool_type == "library":  # of old rows and of restored versions
        tool_type = "langchain"
    auth_method = row.get("auth_method") or _NO_AUTH_METHOD
    return ToolResponse(
        id=row["id"],
        name=row.get("name", ""),
        description=row.get("description", ""),
        instructions=row.get("instructions", ""),
        source_tool=row.get("source_tool"),
        url=row.get("url"),
        has_api_key=bool(row.get("api_key")),
        transport=row.get("transport", "http"),
        tool_type=tool_type,
        is_builtin=bool(row.get("source_tool")),
        auth_method=auth_method,
        deep_agents=bool(row.get("deep_agents")),
    )
