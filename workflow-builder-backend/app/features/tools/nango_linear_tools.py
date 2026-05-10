"""Linear tools backed by Nango OAuth + Linear's official MCP server.

Connects directly to Linear's MCP server at https://mcp.linear.app/mcp
using the OAuth access token managed by Nango. Tools are discovered
dynamically via the MCP protocol at load time.
"""

from typing import Any

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "linear"
LINEAR_MCP_URL = "https://mcp.linear.app/mcp"


async def build_nango_linear_mcp_tools(connection_id: str) -> list[Any]:
    """Discover and create all Linear tools via Linear's official MCP server.

    Uses the OAuth access token from the Nango connection to authenticate
    directly with Linear's MCP endpoint at https://mcp.linear.app/mcp.
    """
    from langchain_mcp_adapters.client import MultiServerMCPClient

    token_source = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    access_token = await token_source.get_access_token()

    client = MultiServerMCPClient({
        "linear": {
            "url": LINEAR_MCP_URL,
            "transport": "streamable_http",
            "headers": {
                "Authorization": f"Bearer {access_token}",
            },
        },
    })
    tools = await client.get_tools()
    logger.info(
        "Loaded %d Linear MCP tools via official server (connection=%s)",
        len(tools), connection_id,
    )
    return tools
