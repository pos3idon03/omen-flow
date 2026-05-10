"""Yahoo Finance tools via the internal yahoo-finance-mcp service.

Connects to the self-hosted MCP server running in the ``mcp-yahoo-finance``
Docker container.  Tools are discovered dynamically via the MCP protocol at
load time and require no external API keys.
"""

from typing import Any

from app.features.tools.tool_manager import REMOTE_MCP_SERVERS, _internal_mcp_headers
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def build_yahoo_finance_mcp_tools() -> list[Any]:
    """Discover and return all Yahoo Finance tools from the internal MCP server."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    url = REMOTE_MCP_SERVERS["yahoo_finance"]
    headers = _internal_mcp_headers()

    conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
    if headers:
        conn["headers"] = headers

    client = MultiServerMCPClient({"yahoo_finance": conn})
    tools = await client.get_tools()
    logger.info("Loaded %d Yahoo Finance MCP tools from internal server", len(tools))
    return tools
