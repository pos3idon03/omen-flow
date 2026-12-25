"""Tool management endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response

from app.dal import tool_dal, tool_oauth_dal
from app.dtos.tool_dto import (
    CreateToolRequest,
    OAuthConnection,
    OAuthConnectionsResponse,
    OAuthFinishRequest,
    OAuthFinishResponse,
    OAuthRedirectUris,
    OAuthStartRequest,
    OAuthStartResponse,
    UpdateToolRequest,
    ToolResponse,
    ToolListResponse,
    TestToolRequest,
    TestToolResponse,
)
from app.features.auth import AuthContext
from app.features.auth.dependencies import get_auth_context, require_builder_dep
from app.features.tools.connection import NO_AUTH_METHOD, address, connection_fields, leads_elsewhere, refuse_connected_app
from app.features.tools.oauth import flow as oauth_flow
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.features.tools.tool_tester import test_tool_connection
from app.features.versioning import version_service
from app.utils.errors import WorkflowBuilderError, ToolNotFoundError
from app.utils.logger import get_logger
from app.utils.url_validator import check_service_url

logger = get_logger(__name__)
router = APIRouter()


def _ensure_server_stays(existing: dict, updates: dict) -> None:
    """Refuse what would lead the key of a built-in tool elsewhere, or make a built-in tool of another one or the reverse."""
    old, new = existing.get("source_tool") or "", updates.get("source_tool", existing.get("source_tool")) or ""
    refused = new != old and (old in BUILTIN_BY_SOURCE or new in BUILTIN_BY_SOURCE)
    if old in BUILTIN_BY_SOURCE and not address(existing.get("url")):
        auth_method = existing.get("auth_method") or NO_AUTH_METHOD
        refused |= bool(address(updates.get("url"))) or updates.get("auth_method", auth_method) != auth_method
    if refused:
        raise WorkflowBuilderError(
            "The address, the source and the authentication of a built-in tool cannot be changed, "
            "and another tool cannot become a built-in one.",
            status_code=422,
        )


@router.post("", response_model=ToolResponse, status_code=201)
async def create_tool(
    request: CreateToolRequest,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Register a new MCP or external tool integration."""
    try:
        refuse_connected_app(request.auth_method)
        if request.url and request.source_tool in BUILTIN_BY_SOURCE:
            raise WorkflowBuilderError("A built-in tool cannot have an address of its own.", status_code=422)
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
            "oauth_client_id": request.oauth_client_id.strip(),
            "oauth_client_secret": request.oauth_client_secret,
            "oauth_scopes": request.oauth_scopes.strip(),
        }
        sent = {**data, "command": request.command, "args": request.args, "env": request.env, "headers": request.headers}
        data |= connection_fields({}, sent, builtin=request.source_tool in BUILTIN_BY_SOURCE)
        if data["url"]:
            check_service_url(data["url"])
        row = await tool_dal.create_tool(data)
        await version_service.snapshot_tool(
            row["id"], row, ctx.user_id, "Initial version",
        )
        return _to_response(row, ctx, set())
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("", response_model=ToolListResponse)
async def list_tools(ctx: AuthContext = Depends(get_auth_context)):
    """List all registered tool integrations. How they are reached by a command or with headers is for builders only."""
    rows = await tool_dal.list_tools()
    connected = await _connected(ctx)
    return ToolListResponse(tools=[_to_response(r, ctx, connected) for r in rows], total=len(rows))


async def _connected(ctx: AuthContext) -> set[str]:
    return {str(c["tool_id"]) for c in await tool_oauth_dal.list_for_user(ctx.user_id)} if ctx.user_id else set()


def _refusal(e: WorkflowBuilderError) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=e.message)


# Static paths first: "/oauth/..." must not be read as a tool id.
@router.get("/oauth/redirect-uris", response_model=OAuthRedirectUris)
async def oauth_redirect_uris(ctx: AuthContext = Depends(require_builder_dep)):
    """The callback addresses to register at a provider, for a client that the builder registers there."""
    return OAuthRedirectUris(**oauth_flow.redirect_uris())


@router.post("/oauth/finish", response_model=OAuthFinishResponse)
async def oauth_finish(request: OAuthFinishRequest, ctx: AuthContext = Depends(get_auth_context)):
    """What the provider gave the callback page: the code becomes tokens of the person who started the sign-in."""
    try:
        return OAuthFinishResponse(**await oauth_flow.finish(
            request.state, ctx.user_id or "", request.code, request.error, request.iss,
        ))
    except WorkflowBuilderError as e:
        raise _refusal(e)


@router.get("/oauth/connections", response_model=OAuthConnectionsResponse)
async def oauth_connections(ctx: AuthContext = Depends(get_auth_context)):
    """One row per OAuth tool: whether the current user has connected an account to it."""
    return OAuthConnectionsResponse(
        connections=[OAuthConnection(**c) for c in await oauth_flow.connections_of(ctx.user_id or "")],
    )


@router.post("/{tool_id}/oauth/start", response_model=OAuthStartResponse)
async def oauth_start(tool_id: str, request: OAuthStartRequest, ctx: AuthContext = Depends(get_auth_context)):
    """Where the browser signs in, to connect the current user's account to this tool."""
    try:
        return OAuthStartResponse(authorization_url=await oauth_flow.start(tool_id, ctx.user_id or "", request.app))
    except WorkflowBuilderError as e:
        raise _refusal(e)


@router.delete("/{tool_id}/oauth/connection", status_code=204)
async def oauth_disconnect(tool_id: str, ctx: AuthContext = Depends(get_auth_context)):
    """Forget the current user's tokens for this tool. The provider may still list the app until they revoke it there."""
    if ctx.user_id:
        await tool_oauth_dal.delete_connection(tool_id, ctx.user_id)
    return Response(status_code=204)


@router.put("/{tool_id}", response_model=ToolResponse)
async def update_tool(
    tool_id: str,
    request: UpdateToolRequest,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Update a tool's name, connection, or configuration. A change of the connection type empties the fields of the other."""
    try:
        updates = request.model_dump(exclude_none=True, exclude={"env", "headers"})
        for field in ("env", "headers"):  # None for a name in them has a meaning
            if (values := getattr(request, field)) is not None:
                updates[field] = values
        if "transport" in updates:
            updates["transport"] = updates["transport"].value
        if "tool_type" in updates:
            updates["tool_type"] = updates["tool_type"].value
        if "auth_method" in updates:
            updates["auth_method"] = updates["auth_method"].value
        for field in ("oauth_client_id", "oauth_scopes"):
            if field in updates:
                updates[field] = updates[field].strip()
        existing = await tool_dal.get_tool(tool_id)
        if not existing:
            raise ToolNotFoundError(tool_id)
        refuse_connected_app(existing.get("auth_method"), updates.get("auth_method"))
        _ensure_server_stays(existing, updates)
        sources = {existing.get("source_tool"), updates.get("source_tool")}
        updates |= connection_fields(existing, updates, builtin=not sources.isdisjoint(BUILTIN_BY_SOURCE))
        if updates.get("url"):
            check_service_url(updates["url"])
        if reset := leads_elsewhere(existing, updates):
            updates["oauth_client"] = ""
        row = await tool_dal.update_tool(tool_id, updates)
        if not row:
            raise ToolNotFoundError(tool_id)
        if reset:  # tokens of one server or client must not reach another
            await tool_oauth_dal.delete_connections(tool_id)
        await version_service.snapshot_tool(
            tool_id, row, ctx.user_id, request.change_summary or "",
        )
        return _to_response(row, ctx, await _connected(ctx))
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
        result = await test_tool_connection(tool_id, api_key, user_id=ctx.user_id or "")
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
        refuse_connected_app(tool.get("auth_method"))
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


def _to_response(row: dict, ctx: AuthContext, connected: set[str]) -> ToolResponse:
    """``connected``: the ids of the tools that the current user has connected an account to."""
    tool_type = row.get("tool_type", "mcp")
    if tool_type == "library":  # of old rows and of restored versions
        tool_type = "langchain"
    auth_method = row.get("auth_method") or NO_AUTH_METHOD
    connection = {
        "command": row.get("command"), "args": row["args"], "env_names": list(row["env"]), "header_names": list(row["headers"]),
    } if ctx.can_mutate_workflows() else {}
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
        oauth_client_id=row.get("oauth_client_id") or "",
        has_oauth_client_secret=bool(row.get("oauth_client_secret")),
        oauth_scopes=row.get("oauth_scopes") or "",
        oauth_connected=str(row["id"]) in connected,
        **connection,
    )
