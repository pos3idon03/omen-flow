"""PayPal tools backed by Nango OAuth + PayPal's official MCP server.

Connects directly to PayPal's MCP server at https://mcp.paypal.com/mcp
using the OAuth access token managed by Nango. Tools are discovered
dynamically via the MCP protocol at load time.
"""

from typing import Any

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "paypal"
PAYPAL_MCP_URL = "https://mcp.paypal.com/mcp"


async def build_nango_paypal_mcp_tools(connection_id: str) -> list[Any]:
    """Discover and create all PayPal tools via PayPal's official MCP server.

    Uses the OAuth access token from the Nango connection to authenticate
    directly with PayPal's MCP endpoint at https://mcp.paypal.com/mcp.
    """
    from langchain_mcp_adapters.client import MultiServerMCPClient

    token_source = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    access_token = await token_source.get_access_token()

    client = MultiServerMCPClient({
        "paypal": {
            "url": PAYPAL_MCP_URL,
            "transport": "streamable_http",
            "headers": {
                "Authorization": f"Bearer {access_token}",
            },
        },
    })
    tools = await client.get_tools()
    logger.info(
        "Loaded %d PayPal MCP tools via official server (connection=%s)",
        len(tools), connection_id,
    )
    return tools
