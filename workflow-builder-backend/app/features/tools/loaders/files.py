"""File download tools."""

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


async def load_file_download_toolkit(_cfg: dict[str, Any]) -> list[Any] | None:
    """Load tools that upload agent-created files to Supabase and return download links."""
    try:
        from app.features.tools.file_download_tool import create_file_download_tools
        tools = create_file_download_tools()
        logger.info("Loaded %d file download tools", len(tools))
        return tools
    except Exception as e:
        logger.error("Failed to load file download toolkit: %s", e)
        return None
