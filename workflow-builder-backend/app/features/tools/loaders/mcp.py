"""MCP loading: the bundled MCP services and custom MCP servers by URL."""

import asyncio
import os
from typing import Any

from app.utils.config import get_env_int
from app.utils.logger import get_logger
from app.utils.url_validator import check_service_url

logger = get_logger(__name__)

MCP_TOOL_LOAD_RETRIES: int = get_env_int("MCP_TOOL_LOAD_RETRIES", 3)
MCP_TOOL_LOAD_RETRY_DELAY: float = float(os.environ.get("MCP_TOOL_LOAD_RETRY_DELAY", "1.0"))

MCP_INTERNAL_API_KEY: str = os.environ.get("MCP_INTERNAL_API_KEY", "")

DRAWIO_MCP_URL = os.environ.get("DRAWIO_MCP_URL", "http://mcp-drawio:8018")
EXCEL_MCP_URL = os.environ.get("EXCEL_MCP_URL", "http://mcp-excel:8023")
MARKITDOWN_MCP_URL = os.environ.get("MARKITDOWN_MCP_URL", "http://mcp-markitdown:8024")
WORD_MCP_URL = os.environ.get("WORD_MCP_URL", "http://mcp-word:8025")
POWERPOINT_MCP_URL = os.environ.get("POWERPOINT_MCP_URL", "http://mcp-powerpoint:8026")
PDF_MCP_URL = os.environ.get("PDF_MCP_URL", "http://mcp-pdf:8027")

REMOTE_MCP_SERVERS: dict[str, str] = {
    "drawio": f"{DRAWIO_MCP_URL}/mcp",
    "excel": f"{EXCEL_MCP_URL}/mcp",
    "markitdown": f"{MARKITDOWN_MCP_URL}/mcp",
    "word": f"{WORD_MCP_URL}/mcp",
    "powerpoint": f"{POWERPOINT_MCP_URL}/mcp",
    "pdf": f"{PDF_MCP_URL}/mcp",
}


def internal_mcp_headers() -> dict[str, str]:
    """Return auth headers for internal MCP service calls."""
    if MCP_INTERNAL_API_KEY:
        return {"x-mcp-api-key": MCP_INTERNAL_API_KEY}
    return {}


async def load_mcp_tools_with_retry(
    loader_name: str,
    connect_and_load: Any,
    *,
    retries: int = MCP_TOOL_LOAD_RETRIES,
    delay: float = MCP_TOOL_LOAD_RETRY_DELAY,
) -> list[Any]:
    """Execute *connect_and_load* with retry on transient MCP failures.

    ``MultiServerMCPClient.get_tools()`` can fail with ``ExceptionGroup``
    / ``TaskGroup`` errors when the streamable-HTTP connection to an MCP
    server drops or times out.  This wrapper retries with exponential
    back-off so a single transient glitch does not leave the agent
    without tools for the entire run.
    """
    last_exc: BaseException | None = None
    for attempt in range(1, retries + 1):
        try:
            return await connect_and_load()
        except Exception as exc:
            last_exc = exc
            detail = str(exc)
            if isinstance(exc, BaseExceptionGroup):
                sub_details = "; ".join(
                    f"{type(e).__name__}: {e}" for e in exc.exceptions
                )
                detail = f"{exc} -> [{sub_details}]"
            if attempt < retries:
                wait = delay * (2 ** (attempt - 1))
                logger.warning(
                    "MCP tool load '%s' failed (attempt %d/%d, retrying in %.1fs): %s",
                    loader_name, attempt, retries, wait, detail,
                )
                await asyncio.sleep(wait)
            else:
                logger.error(
                    "MCP tool load '%s' failed after %d attempts: %s",
                    loader_name, retries, detail,
                )
    raise last_exc  # type: ignore[misc]


def _internal_toolkit_loader(key: str, label: str) -> Any:
    """Build the loader for one bundled MCP service (key in ``REMOTE_MCP_SERVERS``)."""

    async def _load(_cfg: dict[str, Any]) -> list[Any] | None:
        try:
            from langchain_mcp_adapters.client import MultiServerMCPClient

            url = REMOTE_MCP_SERVERS[key]
            headers = internal_mcp_headers()

            async def _connect() -> list[Any]:
                conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
                if headers:
                    conn["headers"] = headers
                client = MultiServerMCPClient({key: conn})
                return await client.get_tools()

            loaded = await load_mcp_tools_with_retry(key, _connect)
            namespace_tool_list(loaded, key)
            logger.info("Loaded %d tools from %s MCP", len(loaded), label)
            return loaded
        except Exception as e:
            logger.error("Failed to load %s toolkit: %s", label, e)
            return None

    _load.__name__ = f"load_{key}_toolkit"
    _load.__doc__ = f"Load all tools from the {label} MCP service."
    return _load


load_drawio_toolkit = _internal_toolkit_loader("drawio", "Draw.io")
load_excel_toolkit = _internal_toolkit_loader("excel", "Excel")
load_markitdown_toolkit = _internal_toolkit_loader("markitdown", "MarkItDown")
load_word_toolkit = _internal_toolkit_loader("word", "Word")
load_powerpoint_toolkit = _internal_toolkit_loader("powerpoint", "PowerPoint")
load_pdf_toolkit = _internal_toolkit_loader("pdf", "PDF")


def build_mcp_url(base_url: str, api_key: str = "") -> str:
    """Append an API key as a query parameter when provided."""
    if api_key:
        separator = "&" if "?" in base_url else "?"
        return f"{base_url}{separator}apikey={api_key}"
    return base_url


def build_mcp_connection(
    url: str, api_key: str = "", auth_method: str = "api_key_query",
) -> dict[str, Any]:
    """Build a MultiServerMCPClient connection dict for a custom server, respecting auth_method.

    Raises ``AddressNotAllowedError`` for an address in the app's own network.
    """
    check_service_url(url)
    conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
    if auth_method == "bearer" and api_key:
        conn["headers"] = {"Authorization": f"Bearer {api_key}"}
    elif auth_method == "api_key_query" and api_key:
        conn["url"] = build_mcp_url(url, api_key)
    return conn


async def load_mcp_tool(cfg: dict[str, Any]) -> Any | None:
    url = cfg.get("url", "")
    api_key = cfg.get("api_key", "")
    auth_method = cfg.get("auth_method", "api_key_query")
    if not url:
        logger.warning("Tool '%s' has no URL, skipping", cfg.get("name"))
        return None

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        name = cfg.get("name", "mcp_tool")

        async def _connect() -> list[Any]:
            conn = build_mcp_connection(url, api_key, auth_method)
            client = MultiServerMCPClient({name: conn})
            return await client.get_tools()

        loaded = await load_mcp_tools_with_retry(name, _connect)
        logger.info("Loaded %d tools from MCP server '%s'", len(loaded), name)
        return loaded
    except Exception as e:
        logger.error("Failed to load MCP tool '%s': %s", cfg.get("name"), e)
        return None


def namespace_tool_list(tools: list[Any], prefix: str) -> None:
    """Prefix every tool's ``.name`` so tools from different sources
    don't collide (e.g. two servers both exposing ``send_message``).

    Also enables ``handle_tool_error`` so that ``ToolException`` raised
    by MCP adapters (e.g. DNS failures, scrape errors) is converted to
    a string return value instead of crashing the agent loop.

    The underlying invocation is unaffected because MCP adapter tools
    capture the original name in a closure, and LangChain toolkit tools
    don't use ``self.name`` for their internal calls.
    """
    for tool in tools:
        original = getattr(tool, "name", "")
        if original and not original.startswith(f"{prefix}_"):
            tool.name = f"{prefix}_{original}"
        if hasattr(tool, "handle_tool_error"):
            tool.handle_tool_error = True
