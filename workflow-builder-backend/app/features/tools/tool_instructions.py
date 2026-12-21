"""MCP interactions for the Tool Instructions Creator page."""

import uuid
from typing import Any

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import ToolException

from app.dal import tool_dal
from app.features.approvals.without_reviewer import why_not_run
from app.features.guardrails.pii_guardrails import PIIGuardedChatModel
from app.features.shared_files import names
from app.features.tools.loaders import google_maps
from app.features.tools.loaders.mcp import (
    REMOTE_MCP_SERVERS,
    get_custom_tools,
    internal_mcp_headers,
)
from app.features.workflow.llm_provider import build_llm_from_config_row
from app.utils.errors import ToolNotFoundError, WorkflowBuilderError
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.run_thread import as_run

logger = get_logger(__name__)


def what_went_wrong(exc: Exception) -> str:
    """For the builder of the tool: what its server said, which ``get_custom_tools`` gives without keys. Nothing else."""
    if isinstance(exc, (ToolException, ConnectionError, TimeoutError, httpx.HTTPError)):
        return str(exc) or type(exc).__name__
    return "The server could not be reached, or did not answer as expected."


async def _get_tool_config(tool_id: str) -> dict[str, Any]:
    """Load and validate a tool config from the database."""
    tool = await tool_dal.get_tool(tool_id)
    if not tool:
        raise ToolNotFoundError(tool_id)
    return tool


def _bundled_service(cfg: dict[str, Any]) -> str | None:
    """The bundled MCP service of a tool. None for a custom server."""
    service = (cfg.get("source_tool") or "").removesuffix("_toolkit")
    return service if service in REMOTE_MCP_SERVERS else None


async def _get_mcp_tools(cfg: dict[str, Any], *, user_id: str) -> list[Any]:
    """Connect to the bundled MCP service or the custom server of a tool, and return the list of LangChain tools.

    An OAuth tool uses the account of ``user_id``, the builder on the page.
    """
    name = cfg.get("name", "mcp_tool")
    if cfg.get("source_tool") == google_maps.SOURCE:  # never at the address of the row: the key is for Google only
        tools = await google_maps.load_google_maps_toolkit(cfg)
        if tools is None:
            raise WorkflowBuilderError(google_maps.UNREACHABLE, status_code=502)
        return tools
    if service := _bundled_service(cfg):
        from langchain_mcp_adapters.client import MultiServerMCPClient

        tools = await MultiServerMCPClient({name: {
            "url": REMOTE_MCP_SERVERS[service], "transport": "streamable_http", "headers": internal_mcp_headers(),
        }}).get_tools()
        if service != "drawio":  # as in the loader for agents: the others read and write files of the shared folder
            for tool in tools:
                names.keep_to_own_files(tool)
        return tools
    return await get_custom_tools(cfg, user_id=user_id)


async def list_mcp_tools(tool_id: str, *, user_id: str) -> list[dict[str, str]]:
    """List all tools exposed by the MCP server behind *tool_id*."""
    cfg = await _get_tool_config(tool_id)
    tools = await _get_mcp_tools(cfg, user_id=user_id)
    return [{"name": t.name, "description": t.description} for t in tools]


async def get_tool_schema(
    tool_id: str, tool_name: str, *, user_id: str,
) -> dict[str, Any]:
    """Return the input schema and description for a specific MCP tool."""
    cfg = await _get_tool_config(tool_id)
    tools = await _get_mcp_tools(cfg, user_id=user_id)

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

    raise WorkflowBuilderError(f"Tool '{tool_name}' not found on the MCP server", status_code=404)


async def _refused(cfg: dict[str, Any], tool_name: str) -> str | None:
    """Why this tool is not run here, or None. Agents know a tool of a bundled service with the service in its name."""
    source, service = cfg.get("source_tool") or "", _bundled_service(cfg)
    if not service and source != google_maps.SOURCE:
        source = ""  # ``_get_mcp_tools`` takes the address of the entry, whatever source it names
    elif service and not tool_name.startswith(f"{service}_"):
        tool_name = f"{service}_{tool_name}"
    return (await why_not_run([
        {"tool_id": str(cfg["id"]), "source_tool": source, "tool_names": [tool_name]},
    ]))(tool_name)


async def invoke_mcp_tool(
    tool_id: str,
    tool_name: str,
    input_data: dict[str, Any],
    *,
    user_id: str,
) -> dict[str, Any]:
    """Invoke a specific tool on the MCP server and return the result."""
    cfg = await _get_tool_config(tool_id)
    tools = await _get_mcp_tools(cfg, user_id=user_id)

    for t in tools:
        if t.name == tool_name:
            if refused := await _refused(cfg, tool_name):
                return {"success": False, "result": None, "error": refused}
            try:
                # A conversation of its own, so it finds no file that another one has made.
                run = {"configurable": {"thread_id": f"instructions-{uuid.uuid4().hex}"}}
                result = await as_run(run, t.ainvoke(input_data))
                return {"success": True, "result": result, "error": None}
            except Exception as exc:
                logger.warning("MCP tool '%s' invocation failed: %s", tool_name, type(exc).__name__)
                return {"success": False, "result": None, "error": what_went_wrong(exc)}

    raise WorkflowBuilderError(f"Tool '{tool_name}' not found on the MCP server", status_code=404)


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
    """Use the primary model to reformat raw notes into a structured skill document.

    The result takes the place of the notes, so it must not hold the marks that the guard puts in the place of
    personal data. Where the guard would change anything, nothing is asked and ``WorkflowBuilderError`` is raised.
    """
    tools_block = ""
    if tools_info:
        lines = [f"- **{t['name']}**: {t['description']}" for t in tools_info]
        tools_block = "\n\nAvailable tools on this MCP server:\n" + "\n".join(lines)

    user_content = f"Raw notes:\n\n{raw_text}{tools_block}"

    llm = await build_llm_from_config_row(None)
    if isinstance(llm, PIIGuardedChatModel) and llm.changes(user_content):
        raise WorkflowBuilderError(
            "These notes, or the descriptions of the tools, hold what looks like personal data, such as an e-mail address "
            "or a phone number. The guard would remove it from the result, so nothing was changed.",
            status_code=400,
        )
    response = await llm.ainvoke([
        SystemMessage(content=PRETTIFY_SYSTEM_PROMPT),
        HumanMessage(content=user_content),
    ])
    return extract_text_content(response.content)
