"""Live connection testing for tools."""

import os
from typing import Any

from app.dal import tool_dal
from app.features.tools.loaders.mcp import (
    REMOTE_MCP_SERVERS,
    build_mcp_connection,
    internal_mcp_headers,
)
from app.features.tracing.tracing_projects import get_playground_project_name, project_scope
from app.utils.errors import ToolNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def test_tool_connection(
    tool_id: str,
    api_key_override: str | None = None,
) -> dict[str, Any]:
    """Run a live connectivity test for a tool and return the result.

    """
    tool = await tool_dal.get_tool(tool_id)
    if not tool:
        raise ToolNotFoundError(tool_id)

    effective_key = api_key_override or tool.get("api_key", "")
    tool_type = tool.get("tool_type", "mcp")
    source = tool.get("source_tool", "")

    with project_scope(get_playground_project_name()):
        if tool_type == "library":
            return _success(
                "Library tool — no connection test needed. "
                "Uses your configured Gemini API key at runtime.",
                {"library": True},
            )
        if source:
            return await _dispatch_builtin_test(source, effective_key)
        auth_method = tool.get("auth_method") or "api_key_query"
        return await _test_mcp(
            tool.get("url", ""), tool.get("name", ""), effective_key, auth_method,
        )


async def _dispatch_builtin_test(source_tool: str, api_key: str) -> dict[str, Any]:
    key = source_tool.removesuffix("_toolkit")
    if key in REMOTE_MCP_SERVERS:
        return await _test_bundled_mcp(key)
    if source_tool == "file_download_toolkit":
        return _success("Runs inside the backend: no connection test needed.")
    tester = _BUILTIN_TESTERS.get(source_tool)
    if not tester:
        return _fail(f"No test handler for built-in tool '{source_tool}'")
    return await tester(api_key)


async def _test_bundled_mcp(key: str) -> dict[str, Any]:
    """List the tools of one bundled MCP service (key in ``REMOTE_MCP_SERVERS``)."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({
            key: {
                "url": REMOTE_MCP_SERVERS[key],
                "transport": "streamable_http",
                "headers": internal_mcp_headers(),
            },
        })
        tools = await client.get_tools()
        return _success(
            f"Connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Test of the bundled MCP service '%s' failed: %s", key, e)
        return _fail(f"MCP connection failed: {e}")


async def _test_searxng(_api_key: str) -> dict[str, Any]:
    """Verify SearxNG connectivity by running a simple search query."""
    searxng_url = os.environ.get("SEARXNG_URL", "http://searxng:8080")
    try:
        from langchain_community.utilities import SearxSearchWrapper

        wrapper = SearxSearchWrapper(searx_host=searxng_url)
        raw = wrapper.results("test", num_results=1)
        result_count = len(raw) if raw else 0
        return _success(
            f"SearxNG connected ({result_count} result(s) from probe query)",
            {"host": searxng_url, "result_count": result_count},
        )
    except Exception as e:
        logger.warning("SearxNG test failed: %s", e)
        return _fail(f"SearxNG connection failed: {e}")


_BUILTIN_TESTERS: dict[str, Any] = {
    "searxng_search": _test_searxng,
    "searxng_academic_search": _test_searxng,
    "searxng_news_search": _test_searxng,
    "searxng_image_search": _test_searxng,
    "searxng_discussion_search": _test_searxng,
}


async def _test_mcp(
    url: str,
    name: str,
    api_key: str = "",
    auth_method: str = "api_key_query",
) -> dict[str, Any]:
    if not url:
        return _fail("MCP tool has no URL configured")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        conn = build_mcp_connection(url, api_key, auth_method)
        client = MultiServerMCPClient({name: conn})
        tools = await client.get_tools()
        return _success(
            f"Connected to MCP server, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("MCP test failed for '%s': %s", name, e)
        return _fail(f"MCP connection failed: {e}")


def _tools_info(tools: list[Any]) -> list[dict[str, str]]:
    """Extract name and description from langchain tool objects."""
    return [{"name": t.name, "description": t.description} for t in tools]


def _success(message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"success": True, "message": message, "details": details or {}}


def _fail(message: str) -> dict[str, Any]:
    return {"success": False, "message": message, "details": {}}
