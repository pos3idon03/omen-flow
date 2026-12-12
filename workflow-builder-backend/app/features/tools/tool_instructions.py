"""MCP interactions for the Tool Instructions Creator page."""

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.dal import tool_dal
from app.features.tools.loaders.mcp import (
    INTERNAL_MCP_KEYS,
    REMOTE_MCP_SERVERS,
    internal_mcp_headers,
)
from app.utils.errors import ToolNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)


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
    built-in servers and per ``auth_method`` for custom ones.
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

    conn: dict[str, Any] = {
        "url": url,
        "transport": "streamable_http",
    }

    if api_key:
        if not source:
            auth_method = cfg.get("auth_method") or "api_key_query"
            if auth_method == "bearer":
                conn["headers"] = {"Authorization": f"Bearer {api_key}"}
            else:
                separator = "&" if "?" in url else "?"
                conn["url"] = f"{url}{separator}apikey={api_key}"
        else:
            conn["headers"] = {"Authorization": f"Bearer {api_key}"}

    source_key = source.replace("_toolkit", "") if source else ""
    if source_key in INTERNAL_MCP_KEYS:
        internal_headers = internal_mcp_headers()
        if internal_headers:
            conn.setdefault("headers", {}).update(internal_headers)

    return {name: conn}


async def _get_mcp_tools(cfg: dict[str, Any]) -> list[Any]:
    """Connect to the MCP server and return the list of LangChain tools."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    conn = _resolve_mcp_connection(cfg)
    client = MultiServerMCPClient(conn)
    return await client.get_tools()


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
