"""Live connection testing for tools."""

from typing import Any

from app.dal import tool_dal
from app.features.tools.loaders import composio, crawl4ai, google_maps, searxng
from app.features.tools.loaders.mcp import (
    REMOTE_MCP_SERVERS,
    get_custom_tools,
    has_server,
    internal_mcp_headers,
)
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.features.tracing.tracing_projects import get_playground_project_name, project_scope
from app.models.enums import AuthMethod
from app.utils.errors import ToolNotConfiguredError, ToolNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def test_tool_connection(
    tool_id: str,
    api_key_override: str | None = None,
    *,
    user_id: str,
) -> dict[str, Any]:
    """Run a live connectivity test for a tool and return the result. An OAuth tool uses the account of ``user_id``."""
    tool = await tool_dal.get_tool(tool_id)
    if not tool:
        raise ToolNotFoundError(tool_id)

    if tool.get("auth_method") == AuthMethod.COMPOSIO:
        return await _test_connected_app(tool, user_id)

    effective_key = api_key_override or tool.get("api_key") or ""
    source = tool.get("source_tool", "")

    with project_scope(get_playground_project_name()):
        if source and (source in BUILTIN_BY_SOURCE or not has_server(tool)):
            if source == google_maps.SOURCE:
                return await _test_google_maps(effective_key)
            return await _dispatch_builtin_test(source)
        return await _test_mcp({**tool, "api_key": effective_key}, user_id=user_id)


async def _test_connected_app(tool: dict[str, Any], user_id: str) -> dict[str, Any]:
    try:
        tools = await composio.load_connected_app(tool, user_id=user_id)
    except ToolNotConfiguredError as exc:
        return _fail(str(exc))
    return _success(f"Your account is connected, with {len(tools)} action(s)", {"tool_count": len(tools), "tools": _tools_info(tools)})


async def _dispatch_builtin_test(source_tool: str) -> dict[str, Any]:
    key = source_tool.removesuffix("_toolkit")
    if key in REMOTE_MCP_SERVERS:
        return await _test_bundled_mcp(key)
    if source_tool == "file_download_toolkit":
        return _success("Runs inside the backend: no connection test needed.")
    tester = _BUILTIN_TESTERS.get(source_tool)
    if not tester:
        return _fail(f"No test handler for built-in tool '{source_tool}'")
    return await tester(source_tool)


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


async def _test_searxng(source: str) -> dict[str, Any]:
    """Run a search of this tool. Passes only with a result: engines that are blocked give an empty list."""
    try:
        results, blocked = await searxng.ask(source, "python")
    except searxng.SearxngUnavailableError as exc:
        return _fail(f"SearXNG could not be reached ({exc})")
    silent = f" These engines did not answer: {blocked}." if blocked else ""
    if not results:
        return _fail(f"SearXNG answers, but this search gave no results.{silent}")
    return _success(f"The search gave {len(results)} result(s).{silent}", {"result_count": len(results)})


async def _test_crawl4ai(_source: str) -> dict[str, Any]:
    try:
        await crawl4ai.check_service()
    except crawl4ai.ReaderUnavailableError as exc:
        return _fail(str(exc))
    return _success("The service that reads web pages runs and takes the token.")


async def _test_google_maps(key: str) -> dict[str, Any]:
    try:
        await google_maps.check_key(key)
    except (ToolNotConfiguredError, ConnectionError) as exc:
        return _fail(str(exc))
    return _success("Google Maps takes the key and found a place.")


_BUILTIN_TESTERS: dict[str, Any] = {
    **dict.fromkeys(searxng.PLACES, _test_searxng),
    "crawl4ai": _test_crawl4ai,
}


async def _test_mcp(tool: dict[str, Any], *, user_id: str) -> dict[str, Any]:
    if not has_server(tool):
        return _fail("MCP tool has no URL or command configured")
    try:
        tools = await get_custom_tools(tool, user_id=user_id)
        return _success(
            f"Connected to MCP server, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("MCP test failed for '%s': %s", tool.get("name"), e)
        return _fail(f"MCP connection failed: {e}")


def _tools_info(tools: list[Any]) -> list[dict[str, str]]:
    """Extract name and description from langchain tool objects."""
    return [{"name": t.name, "description": t.description} for t in tools]


def _success(message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"success": True, "message": message, "details": details or {}}


def _fail(message: str) -> dict[str, Any]:
    return {"success": False, "message": message, "details": {}}
