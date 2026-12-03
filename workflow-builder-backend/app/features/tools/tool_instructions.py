"""MCP interactions for the Tool Instructions Creator page."""

import importlib
import json as _json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.dal import tool_dal
from app.features.tools.tool_manager import (
    INTERNAL_MCP_KEYS,
    REMOTE_MCP_SERVERS,
    _internal_mcp_headers,
)
from app.utils.errors import ToolNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)

QUERY_PARAM_AUTH_SOURCES = frozenset({"alphavantage"})

JSON_HEADER_AUTH_SOURCES: dict[str, dict[str, str]] = {
    "mydata_toolkit": {
        "user_id": "x-mydata-user-id",
        "subscription_key": "x-mydata-subscription-key",
    },
}

OAUTH_TOKEN_EXTRACTORS: dict[str, str] = {}

NANGO_MCP_SOURCES = frozenset({
    "nango_slack_toolkit",
    "nango_asana_toolkit",
    "nango_notion_toolkit",
    "nango_github_toolkit",
    "nango_atlassian_toolkit",
    "nango_linear_toolkit",
    "nango_figma_toolkit",
    "nango_paypal_toolkit",
    "nango_square_toolkit",
})
"""OAuth toolkits that use their vendor's official MCP server."""


async def _get_tool_config(tool_id: str) -> dict[str, Any]:
    """Load and validate a tool config from the database."""
    tool = await tool_dal.get_tool(tool_id)
    if not tool:
        raise ToolNotFoundError(tool_id)
    return tool



def _resolve_mcp_connection(cfg: dict[str, Any]) -> dict[str, Any]:
    """Build the MultiServerMCPClient connection dict for a tool config.

    Handles built-in MCP tools (using REMOTE_MCP_SERVERS) and custom MCP
    tools (using the url field).  Auth is applied as a Bearer header for
    built-in servers and as a query-param for custom / alphavantage.
    """
    source = cfg.get("source_tool", "")
    api_key = cfg.get("api_key", "")
    name = cfg.get("name", "mcp_tool")

    if source:
        source_key = source.replace("_toolkit", "")
        url = REMOTE_MCP_SERVERS.get(source_key, REMOTE_MCP_SERVERS.get(source, ""))
        if not url:
            url = cfg.get("url", "")
    else:
        url = cfg.get("url", "")

    if not url:
        raise ValueError(f"Tool '{name}' has no MCP URL configured")

    effective_token = api_key
    extractor_path = OAUTH_TOKEN_EXTRACTORS.get(source)
    if extractor_path and api_key:
        module_path, func_name = extractor_path.rsplit(".", 1)
        mod = importlib.import_module(module_path)
        fn = getattr(mod, func_name)
        extracted = fn(api_key)
        if extracted:
            effective_token = extracted

    conn: dict[str, Any] = {
        "url": url,
        "transport": "streamable_http",
    }

    if effective_token:
        header_map = JSON_HEADER_AUTH_SOURCES.get(source)
        if header_map:
            try:
                creds = _json.loads(effective_token)
                conn["headers"] = {
                    header: creds[key]
                    for key, header in header_map.items()
                    if creds.get(key)
                }
            except (_json.JSONDecodeError, KeyError):
                conn["headers"] = {"Authorization": f"Bearer {effective_token}"}
        elif source in QUERY_PARAM_AUTH_SOURCES:
            separator = "&" if "?" in url else "?"
            conn["url"] = f"{url}{separator}apikey={effective_token}"
        elif not source:
            auth_method = cfg.get("auth_method") or "api_key_query"
            if auth_method == "bearer":
                conn["headers"] = {"Authorization": f"Bearer {effective_token}"}
            else:
                separator = "&" if "?" in url else "?"
                conn["url"] = f"{url}{separator}apikey={effective_token}"
        else:
            conn["headers"] = {"Authorization": f"Bearer {effective_token}"}

    source_key = source.replace("_toolkit", "") if source else ""
    if source_key in INTERNAL_MCP_KEYS:
        internal_headers = _internal_mcp_headers()
        if internal_headers:
            conn.setdefault("headers", {}).update(internal_headers)

    return {name: conn}


async def _get_mcp_tools(cfg: dict[str, Any]) -> list[Any]:
    """Connect to the MCP server and return the list of LangChain tools."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    source = cfg.get("source_tool", "")
    if source in NANGO_MCP_SOURCES:
        return await _get_nango_proxy_tools(cfg)

    conn = _resolve_mcp_connection(cfg)
    client = MultiServerMCPClient(conn)
    return await client.get_tools()


NANGO_EXTERNAL_MCP_SOURCES = frozenset({
    "nango_slack_toolkit",
    "nango_asana_toolkit",
    "nango_github_toolkit",
    "nango_notion_toolkit",
    "nango_atlassian_toolkit",
    "nango_linear_toolkit",
    "nango_figma_toolkit",
    "nango_paypal_toolkit",
    "nango_square_toolkit",
})


async def _get_nango_proxy_tools(cfg: dict[str, Any]) -> list[Any]:
    """Load tools for Nango OAuth integrations.

    For proxy-based integrations (e.g. Slack), instantiates the hand-written
    tools. For external MCP integrations (e.g. Asana), connects to the
    vendor's official MCP server using the Nango-managed OAuth token.
    """
    from app.dal import nango_connection_dal

    source = cfg.get("source_tool", "")
    name = cfg.get("name", "mcp_tool")
    row = await nango_connection_dal.get_any_connection(source)
    if not row:
        raise ValueError(
            f"No active Nango connection found for '{name}'. "
            f"Please authenticate with the integration first."
        )
    connection_id = row["connection_id"]

    if source in NANGO_EXTERNAL_MCP_SOURCES:
        return await _load_nango_mcp_tools(source, connection_id)
    return _load_nango_proxy_tools(source, connection_id)


def _load_nango_proxy_tools(source: str, connection_id: str) -> list[Any]:
    """Instantiate the proxy-based tools for a given Nango source.

    Only used for sources in NANGO_MCP_SOURCES that are NOT in
    NANGO_EXTERNAL_MCP_SOURCES (i.e. purely proxy-based with no official
    MCP server). After migrating all sources to external MCP, this is a
    safety net.
    """
    raise ValueError(f"No proxy tool builder for source '{source}'")


async def _load_nango_mcp_tools(source: str, connection_id: str) -> list[Any]:
    """Load tools from an external MCP server using Nango OAuth token."""
    if source == "nango_slack_toolkit":
        from app.features.tools.nango_slack_tools import build_nango_slack_mcp_tools
        return await build_nango_slack_mcp_tools(connection_id=connection_id)
    elif source == "nango_asana_toolkit":
        from app.features.tools.nango_asana_tools import build_nango_asana_tools
        return await build_nango_asana_tools(connection_id=connection_id)
    elif source == "nango_github_toolkit":
        from app.features.tools.nango_github_tools import build_nango_github_mcp_tools
        return await build_nango_github_mcp_tools(connection_id=connection_id)
    elif source == "nango_notion_toolkit":
        from app.features.tools.nango_notion_tools import build_nango_notion_mcp_tools
        return await build_nango_notion_mcp_tools(connection_id=connection_id)
    elif source == "nango_atlassian_toolkit":
        from app.features.tools.nango_atlassian_tools import build_nango_atlassian_mcp_tools
        return await build_nango_atlassian_mcp_tools(connection_id=connection_id)
    elif source == "nango_linear_toolkit":
        from app.features.tools.nango_linear_tools import build_nango_linear_mcp_tools
        return await build_nango_linear_mcp_tools(connection_id=connection_id)
    elif source == "nango_figma_toolkit":
        from app.features.tools.nango_figma_tools import build_nango_figma_mcp_tools
        return await build_nango_figma_mcp_tools(connection_id=connection_id)
    elif source == "nango_paypal_toolkit":
        from app.features.tools.nango_paypal_tools import build_nango_paypal_mcp_tools
        return await build_nango_paypal_mcp_tools(connection_id=connection_id)
    elif source == "nango_square_toolkit":
        from app.features.tools.nango_square_tools import build_nango_square_mcp_tools
        return await build_nango_square_mcp_tools(connection_id=connection_id)
    raise ValueError(f"No MCP tool builder for source '{source}'")


async def list_mcp_tools(tool_id: str) -> list[dict[str, str]]:
    """List all tools exposed by the MCP server behind *tool_id*."""
    cfg = await _get_tool_config(tool_id)
    tools = await _get_mcp_tools(cfg)
    return [{"name": t.name, "description": t.description} for t in tools]


async def get_tool_schema(
    tool_id: str, tool_name: str
) -> dict[str, Any]:
    """Return the input schema and description for a specific MCP tool."""
    cfg = await _get_tool_config(tool_id)
    tools = await _get_mcp_tools(cfg)

    for t in tools:
        if t.name == tool_name:
            schema = {}
            if hasattr(t, "args_schema") and t.args_schema is not None:
                raw = t.args_schema
                schema = raw if isinstance(raw, dict) else raw.schema()
            return {
                "tool_name": t.name,
                "input_schema": schema,
                "description": t.description,
            }

    raise ValueError(f"Tool '{tool_name}' not found on the MCP server")


async def invoke_mcp_tool(
    tool_id: str,
    tool_name: str,
    input_data: dict[str, Any],
) -> dict[str, Any]:
    """Invoke a specific tool on the MCP server and return the result."""
    cfg = await _get_tool_config(tool_id)
    tools = await _get_mcp_tools(cfg)

    for t in tools:
        if t.name == tool_name:
            try:
                result = await t.ainvoke(input_data)
                return {"success": True, "result": result, "error": None}
            except Exception as exc:
                logger.warning("MCP tool '%s' invocation failed: %s", tool_name, exc)
                return {"success": False, "result": None, "error": str(exc)}

    raise ValueError(f"Tool '{tool_name}' not found on the MCP server")


PRETTIFY_SYSTEM_PROMPT = """\
You are an expert at writing tool instruction documents for AI agents.

Given raw notes about a tool (tool names, descriptions, schemas, example \
invocations and results), produce a clean, structured skill document in \
Markdown that an AI agent can use as its reference guide.

The document MUST include:
1. **CAPABILITIES** – a section listing every available tool with a short \
   description of what it does and its key parameters.
2. **TOOL SELECTION GUIDE** – a decision table mapping common user intents \
   to the right tool(s) to call.
3. **BEST PRACTICES** – tips on ordering calls, handling async results, \
   error handling, and any caveats.
4. **EXAMPLE SEQUENCES** – 2-3 realistic multi-step workflows that chain \
   tools together, showing the order of calls and what to pass between them.

Keep the tone concise and imperative (like a reference card). Use Markdown \
headers, bullet lists, and bold tool names. Do NOT invent tools that are not \
in the provided data.

Return ONLY the formatted document, no preamble.
"""


async def prettify_instructions(
    raw_text: str,
    tools_info: list[dict[str, str]],
) -> str:
    """Use an LLM to reformat raw notes into a structured skill document."""
    from langchain_litellm import ChatLiteLLM

    tools_block = ""
    if tools_info:
        lines = [f"- **{t['name']}**: {t['description']}" for t in tools_info]
        tools_block = "\n\nAvailable tools on this MCP server:\n" + "\n".join(lines)

    user_content = f"Raw notes:\n\n{raw_text}{tools_block}"

    from app.utils.config import get_llm_config

    cfg = get_llm_config()
    extra: dict[str, Any] = {}
    if cfg.get("api_base"):
        extra["api_base"] = cfg["api_base"]
    llm = ChatLiteLLM(
        model=cfg["model"],
        temperature=0.2,
        max_tokens=8192,
        **extra,
    )
    response = await llm.ainvoke([
        SystemMessage(content=PRETTIFY_SYSTEM_PROMPT),
        HumanMessage(content=user_content),
    ])
    return response.content
