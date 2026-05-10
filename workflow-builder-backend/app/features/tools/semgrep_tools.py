"""Semgrep tools via official MCP server (open, no auth required).

Connects directly to Semgrep's MCP server at https://mcp.semgrep.ai/mcp.
No authentication is needed. Tools are discovered dynamically via the MCP
protocol at load time.
"""

from typing import Any

from app.features.tools.tool_manager import REMOTE_MCP_SERVERS
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def build_semgrep_mcp_tools() -> list[Any]:
    """Discover and create all Semgrep tools via Semgrep's official MCP server."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    client = MultiServerMCPClient({
        "semgrep": {
            "url": REMOTE_MCP_SERVERS["semgrep"],
            "transport": "streamable_http",
        },
    })
    tools = await client.get_tools()
    logger.info("Loaded %d Semgrep MCP tools via official server", len(tools))
    return tools
