"""Sandbox CLI tools."""

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


async def load_sandbox_toolkit(_cfg: dict[str, Any]) -> list[Any] | None:
    """Load sandbox CLI tools (calls the Sandbox service REST API)."""
    try:
        from app.features.tools.sandbox_tool import create_sandbox_tools
        tools, _session = create_sandbox_tools()
        logger.info("Loaded %d sandbox CLI tools", len(tools))
        return tools
    except Exception as e:
        logger.error("Failed to load sandbox toolkit: %s", e)
        return None
