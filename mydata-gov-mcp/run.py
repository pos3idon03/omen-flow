"""Entry point for the myDATA MCP server with Docker-safe transport settings."""

from mcp.server.transport_security import TransportSecuritySettings
from mydata_mcp.server import mcp

mcp.settings.transport_security = TransportSecuritySettings(
    enable_dns_rebinding_protection=False,
)

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
