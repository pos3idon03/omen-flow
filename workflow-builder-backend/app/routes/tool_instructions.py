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
from app.features.auth.dependencies import require_builder_dep
from app.features.tools.tool_instructions import (
    get_tool_schema,
    invoke_mcp_tool,
    list_mcp_tools,
    prettify_instructions,
)
from app.utils.errors import ToolNotFoundError, WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get(
    "/{tool_id}/instructions/mcp-tools",
    response_model=ListMcpToolsResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def list_tools_endpoint(tool_id: str):
    """List all tools exposed by the MCP server behind this tool."""
    try:
        tools = await list_mcp_tools(tool_id)
        return ListMcpToolsResponse(
            tools=[McpToolInfo(**t) for t in tools],
        )
    except ToolNotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except ValueError as e:
        logger.warning("MCP tools listing failed for %s: %s", tool_id, e)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Failed to list MCP tools for %s: %s", tool_id, e)
        raise HTTPException(status_code=502, detail=f"MCP connection failed: {e}")


@router.get(
    "/{tool_id}/instructions/mcp-tools/{tool_name}/schema",
    response_model=ToolSchemaResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def get_schema_endpoint(tool_id: str, tool_name: str):
    """Return the input schema for a specific MCP tool."""
    try:
        schema = await get_tool_schema(tool_id, tool_name)
        return ToolSchemaResponse(**schema)
    except ToolNotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error("Failed to get schema for %s/%s: %s", tool_id, tool_name, e)
        raise HTTPException(status_code=502, detail=f"MCP connection failed: {e}")


@router.post(
    "/{tool_id}/instructions/mcp-tools/invoke",
    response_model=InvokeMcpToolResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def invoke_tool_endpoint(tool_id: str, request: InvokeMcpToolRequest):
    """Invoke a specific tool on the MCP server."""
    try:
        result = await invoke_mcp_tool(
            tool_id, request.tool_name, request.input_data,
        )
        return InvokeMcpToolResponse(**result)
    except ToolNotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error("Failed to invoke %s on %s: %s", request.tool_name, tool_id, e)
        raise HTTPException(status_code=502, detail=f"MCP invocation failed: {e}")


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
    except Exception as e:
        logger.error("Prettify failed for tool %s: %s", tool_id, e)
        raise HTTPException(status_code=500, detail=f"LLM formatting failed: {e}")
