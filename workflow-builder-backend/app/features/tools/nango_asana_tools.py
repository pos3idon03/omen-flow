"""Asana tools backed by Nango OAuth + Asana's official MCP server.

Connects directly to Asana's MCP server at https://mcp.asana.com/v2/mcp
using the OAuth access token managed by Nango. Tools are discovered
dynamically via the MCP protocol at load time.
"""

from typing import Any

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "asana-mcp"
ASANA_MCP_URL = "https://mcp.asana.com/v2/mcp"


async def build_nango_asana_tools(connection_id: str) -> list[Any]:
    """Discover and create all Asana tools via Asana's official MCP server.

    Uses the OAuth access token from the Nango connection to authenticate
    directly with Asana's MCP endpoint at https://mcp.asana.com/v2/mcp.
    """
    from langchain_mcp_adapters.client import MultiServerMCPClient

    token_source = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    access_token = await token_source.get_access_token()

    client = MultiServerMCPClient({
        "asana": {
            "url": ASANA_MCP_URL,
            "transport": "streamable_http",
            "headers": {
                "Authorization": f"Bearer {access_token}",
            },
        },
    })
    tools = await client.get_tools()
    logger.info(
        "Loaded %d Asana MCP tools via official server (connection=%s)",
        len(tools), connection_id,
    )
    return tools
