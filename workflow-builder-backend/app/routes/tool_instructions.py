"""Endpoints for the Tool Instructions Creator page."""

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.tool_instruction_dto import (
    InvokeMcpToolRequest,
    InvokeMcpToolResponse,
    ListMcpToolsResponse,
    McpToolInfo,
    PrettifyRequest,
    PrettifyResponse,
    ToolSchemaResponse,
)
from app.features.auth import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.features.tools.tool_instructions import (
    get_tool_schema,
    invoke_mcp_tool,
    list_mcp_tools,
    notes_from_the_tools,
    prettify_instructions,
    what_went_wrong,
)
from app.routes.refusal import Refusal
from app.utils.errors import WorkflowBuilderError, text_for_people
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


def _refused(tool_id: str, exc: Exception) -> HTTPException:
    if isinstance(exc, WorkflowBuilderError):
        return Refusal(exc)
    logger.error("MCP server of tool %s not used: %s", tool_id, type(exc).__name__)
    return HTTPException(status_code=502, detail=f"MCP connection failed: {what_went_wrong(exc)}")


@router.get(
    "/{tool_id}/instructions/mcp-tools",
    response_model=ListMcpToolsResponse,
)
async def list_tools_endpoint(tool_id: str, ctx: AuthContext = Depends(require_builder_dep)):
    """List all tools exposed by the MCP server behind this tool."""
    try:
        tools = await list_mcp_tools(tool_id, user_id=ctx.user_id or "")
        return ListMcpToolsResponse(
            tools=[McpToolInfo(**t) for t in tools],
        )
    except Exception as e:
        raise _refused(tool_id, e)


@router.get(
    "/{tool_id}/instructions/mcp-tools/{tool_name}/schema",
    response_model=ToolSchemaResponse,
)
async def get_schema_endpoint(tool_id: str, tool_name: str, ctx: AuthContext = Depends(require_builder_dep)):
    """Return the input schema for a specific MCP tool."""
    try:
        schema = await get_tool_schema(tool_id, tool_name, user_id=ctx.user_id or "")
        return ToolSchemaResponse(**schema)
    except Exception as e:
        raise _refused(tool_id, e)


@router.post(
    "/{tool_id}/instructions/mcp-tools/invoke",
    response_model=InvokeMcpToolResponse,
)
async def invoke_tool_endpoint(tool_id: str, request: InvokeMcpToolRequest, ctx: AuthContext = Depends(require_builder_dep)):
    """Invoke a specific tool on the MCP server."""
    try:
        result = await invoke_mcp_tool(
            tool_id, request.tool_name, request.input_data, user_id=ctx.user_id or "",
        )
        return InvokeMcpToolResponse(**result)
    except Exception as e:
        raise _refused(tool_id, e)


@router.post(
    "/{tool_id}/instructions/prettify",
    response_model=PrettifyResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def prettify_endpoint(tool_id: str, request: PrettifyRequest):
    """Use an LLM to reformat raw notes into a structured skill document."""
    try:
        formatted = await prettify_instructions(
            request.raw_text,
            [t.model_dump() for t in request.tools_info],
        )
        return PrettifyResponse(formatted_text=formatted)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=text_for_people(e))
    except Exception as e:
        logger.error("Prettify failed for tool %s: %s", tool_id, type(e).__name__)
        raise HTTPException(status_code=500, detail=text_for_people(e))


@router.post(
    "/{tool_id}/instructions/draft",
    response_model=PrettifyResponse,
)
async def draft_endpoint(tool_id: str, ctx: AuthContext = Depends(require_builder_dep)):
    """Draft the instructions from the tools the MCP server offers. Nothing is saved: the builder reviews it."""
    try:
        notes = await notes_from_the_tools(tool_id, user_id=ctx.user_id or "")
    except Exception as e:
        raise _refused(tool_id, e) from None
    try:
        return PrettifyResponse(formatted_text=await prettify_instructions(notes, []))
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=text_for_people(e)) from None
    except Exception as e:
        logger.error("Draft of the instructions failed for tool %s: %s", tool_id, type(e).__name__)
        raise HTTPException(status_code=500, detail=text_for_people(e)) from None
