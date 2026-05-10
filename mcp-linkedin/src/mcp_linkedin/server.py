"""FastMCP server instance and tool registration for LinkedIn MCP."""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("mcp-linkedin")


def register_tools() -> None:
    """Import tool modules so their @mcp.tool() decorators execute."""
    from .tools import comments  # noqa: F401
    from .tools import organizations  # noqa: F401
    from .tools import posts  # noqa: F401
    from .tools import profile  # noqa: F401
    from .tools import reactions  # noqa: F401
