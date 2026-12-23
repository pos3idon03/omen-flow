"""MCP loading: the bundled MCP services and custom MCP servers by URL."""

import asyncio
import functools
import json
import logging
import os
import re
from typing import Any
from urllib.parse import parse_qsl, quote, quote_plus, urlsplit

import httpx
from langchain_core.tools import ToolException

from app.features.channels.channel_secrets import scrub
from app.features.claims.check import keep_to_material
from app.features.shared_files import names
from app.features.tools.connection import VALUES_UNREADABLE
from app.features.tools.loaders import mcp_runner
from app.features.tools.oauth import runtime as oauth_runtime
from app.models.enums import AuthMethod
from app.utils.config import get_env_int, get_mcp_call_timeout
from app.utils.errors import ToolNotConfiguredError, WorkflowBuilderError
from app.utils.logger import get_logger
from app.utils.tool_outcome import OWN_FILES
from app.utils.url_validator import check_service_url, checked_client

logger = get_logger(__name__)
# The MCP library says at each call of ``_look_at`` that its tool is not listed, which it is not on purpose.
logging.getLogger("client").addFilter(lambda record: "Tool check_presentation not listed" not in record.getMessage())

MCP_TOOL_LOAD_RETRIES: int = get_env_int("MCP_TOOL_LOAD_RETRIES", 3)
MCP_TOOL_LOAD_RETRY_DELAY: float = float(os.environ.get("MCP_TOOL_LOAD_RETRY_DELAY", "1.0"))

LIST_SECONDS = 60  # for the list of tools of a server that runs already

MCP_INTERNAL_API_KEY: str = os.environ.get("MCP_INTERNAL_API_KEY", "")

DRAWIO_MCP_URL = os.environ.get("DRAWIO_MCP_URL", "http://mcp-drawio:8018")
EXCEL_MCP_URL = os.environ.get("EXCEL_MCP_URL", "http://mcp-excel:8023")
MARKITDOWN_MCP_URL = os.environ.get("MARKITDOWN_MCP_URL", "http://mcp-markitdown:8024")
WORD_MCP_URL = os.environ.get("WORD_MCP_URL", "http://mcp-word:8025")
POWERPOINT_MCP_URL = os.environ.get("POWERPOINT_MCP_URL", "http://mcp-powerpoint:8026")
PDF_MCP_URL = os.environ.get("PDF_MCP_URL", "http://mcp-pdf:8027")
YAHOO_FINANCE_MCP_URL = os.environ.get("YAHOO_FINANCE_MCP_URL", "http://mcp-yahoo-finance:8019")

REMOTE_MCP_SERVERS: dict[str, str] = {
    "drawio": f"{DRAWIO_MCP_URL}/mcp",
    "excel": f"{EXCEL_MCP_URL}/mcp",
    "markitdown": f"{MARKITDOWN_MCP_URL}/mcp",
    "word": f"{WORD_MCP_URL}/mcp",
    "powerpoint": f"{POWERPOINT_MCP_URL}/mcp",
    "pdf": f"{PDF_MCP_URL}/mcp",
    "yahoo_finance": f"{YAHOO_FINANCE_MCP_URL}/mcp",
}
WITHOUT_FILES = frozenset({"drawio", "yahoo_finance"})  # the others read and write files of the shared folder, by name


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
            if isinstance(exc, WorkflowBuilderError) or getattr(exc, "final", False):  # no use in trying again
                raise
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


_STRUCTURES: dict[str, type] = {"array": list, "object": dict}


def _read_json(name: str, value: Any, schema: dict[str, Any]) -> Any:
    """``value``, or what it holds when it is a text with the JSON of a list or an object. ``ValueError`` when that is not
    what the schema asks for."""
    kinds = {kind.get("type") for kind in (schema, *schema.get("anyOf", ()))} - {None}
    wanted = kinds & _STRUCTURES.keys()
    if not isinstance(value, str) or (kinds and not wanted):
        return value
    must = bool(wanted) and "string" not in kinds
    found: Any = value
    try:
        while isinstance(found, str):  # some models write JSON in JSON
            found = json.loads(found)
    except json.JSONDecodeError as exc:
        if not must:
            return value
        raise ValueError(f'"{name}" is a text, and its JSON is broken: {exc}. Give the value itself, not a text with it.') from None
    except RecursionError:
        found = None
    if type(found) in ({_STRUCTURES[kind] for kind in wanted} or _STRUCTURES.values()) or (found is None and "null" in kinds):
        return found
    if not must:
        return value
    raise ValueError(f'"{name}" must be {" or ".join("a list" if kind == "array" else "an object" for kind in sorted(wanted))}.')


def read_json_arguments(tool: Any) -> None:
    """Let a tool of a bundled service read a list or an object that the model gave as a text with JSON.

    LangChain does not compare the arguments with the schema of a server, and FastMCP reads such a text at the top level of
    the arguments. So whatever looks for files or sentences in them has to see what the service will see.
    """
    call = tool.coroutine
    known = tool.args_schema.get("properties", {}) if isinstance(tool.args_schema, dict) else {}

    @functools.wraps(call)
    async def run(*args: Any, **kwargs: Any) -> Any:
        try:
            kwargs = {key: _read_json(key, value, known[key]) if key in known else value for key, value in kwargs.items()}
        except ValueError as exc:
            raise ToolException(f"Invalid arguments for tool {tool.name}: {exc}") from None
        return await call(*args, **kwargs)

    tool.coroutine = run


def _look_at(conn: dict[str, Any]) -> Any:
    """What tells the problems of a plan for a deck without making the file. The service does not list it, so no model gets
    it, and an older service answers that it does not know it."""
    from langchain_mcp_adapters import tools
    from mcp.types import Tool

    tool = tools.convert_mcp_tool_to_langchain_tool(
        None, Tool(name="check_presentation", inputSchema={"type": "object", "properties": {}}), connection=conn,
    )
    names.keep_to_own_files(tool)
    return tool.coroutine


def _internal_toolkit_loader(key: str, label: str) -> Any:
    """Build the loader for one bundled MCP service (key in ``REMOTE_MCP_SERVERS``)."""

    async def _load(_cfg: dict[str, Any]) -> list[Any] | None:
        try:
            from langchain_mcp_adapters.client import MultiServerMCPClient

            url = REMOTE_MCP_SERVERS[key]
            headers = internal_mcp_headers()

            # The library gives up after 300 seconds, also when the agent would wait longer.
            conn: dict[str, Any] = {
                "url": url, "transport": "streamable_http", "sse_read_timeout": float(get_mcp_call_timeout()),
            }
            if headers:
                conn["headers"] = headers

            async def _connect() -> list[Any]:
                client = MultiServerMCPClient({key: conn})
                return await client.get_tools()

            loaded = await load_mcp_tools_with_retry(key, _connect)
            namespace_tool_list(loaded, key)
            if key not in WITHOUT_FILES:
                look_at = _look_at(conn) if key == "powerpoint" else None
                for tool in loaded:
                    names.keep_to_own_files(tool)
                    keep_to_material(tool, look_at)
                    read_json_arguments(tool)  # around both of them, as they look into the arguments
                    tool.metadata = {**(tool.metadata or {}), OWN_FILES: True}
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
load_yahoo_finance_toolkit = _internal_toolkit_loader("yahoo_finance", "Yahoo Finance")


def build_mcp_url(base_url: str, api_key: str = "") -> str:
    """Append an API key as a query parameter when provided."""
    if api_key:
        separator = "&" if "?" in base_url else "?"
        return f"{base_url}{separator}apikey={api_key}"
    return base_url


def build_mcp_connection(
    url: str, api_key: str = "", auth_method: str = "api_key_query", *,
    transport: str = "http", headers: dict[str, str] | None = None, auth: httpx.Auth | None = None,
) -> dict[str, Any]:
    """Build a MultiServerMCPClient connection dict for a custom server, respecting auth_method.

    Raises ``AddressNotAllowedError`` for an address in the app's own network.
    """
    check_service_url(url)
    conn: dict[str, Any] = {"url": url, "transport": "streamable_http", "httpx_client_factory": checked_client}
    if headers:
        conn["headers"] = headers
    if transport == "sse":
        # As long as for streamable HTTP, where the library waits longer by itself.
        conn |= {"transport": "sse", "timeout": 30.0}
    if auth:
        conn["auth"] = auth
    if auth_method == "bearer" and api_key:
        conn["headers"] = {**(headers or {}), "Authorization": f"Bearer {api_key}"}
    elif auth_method == "api_key_query" and api_key:
        conn["url"] = build_mcp_url(url, api_key)
    return conn


def _told(exc: BaseException) -> str:
    """The text of an error. For a group of them, which the MCP library raises, what is in it."""
    if isinstance(exc, BaseExceptionGroup):
        return "; ".join(_told(e) for e in exc.exceptions)
    return str(exc) or type(exc).__name__


def has_server(cfg: dict[str, Any]) -> bool:
    """Whether this row is a custom MCP server: it has an address, or a command for the runner service."""
    return bool(cfg.get("command") if cfg.get("transport") == "stdio" else (cfg.get("url") or "").strip())


_SCHEME = re.compile(r"^(?:bearer|basic|token|apikey|api-key)\s+", re.I)  # before the key in a header


def _secret_texts(values: dict[str, str]) -> tuple[str, ...]:
    """The forms in which values of headers or variables can stand in an error."""
    parts = {part for value in values.values() for part in (value, *value.splitlines(), _SCHEME.sub("", value))}
    return tuple({
        form for part in parts
        for form in (part, quote(part), quote(part, safe=""), quote_plus(part), json.dumps(part)[1:-1], repr(part)[1:-1])
    })


async def get_custom_tools(cfg: dict[str, Any], *, user_id: str) -> list[Any]:
    """The tools of a custom MCP server: the one way from the row of a tool to what agents call.

    ``user_id`` is whom the tools act for: an OAuth tool uses that person's account, and no other.
    """
    name = cfg.get("name") or "mcp_tool"
    if not has_server(cfg):
        raise WorkflowBuilderError(f"Tool '{name}' has no MCP URL or command configured", status_code=400)
    if ("env" if cfg.get("transport") == "stdio" else "headers") in cfg.get("unreadable", ()):
        raise ToolNotConfiguredError(VALUES_UNREADABLE)
    if cfg.get("transport") != "stdio":
        auth, tokens = None, ()
        if cfg.get("auth_method") == AuthMethod.OAUTH:
            auth = await oauth_runtime.auth_for(cfg, user_id)
            cfg, tokens = {**auth.tool, "api_key": ""}, auth.secrets()
        api_key, headers = cfg.get("api_key") or "", cfg.get("headers") or {}
        conn = build_mcp_connection(
            cfg["url"], api_key, cfg.get("auth_method") or "api_key_query", transport=cfg.get("transport") or "http",
            headers=headers, auth=auth,
        )
        return await tools_of(name, conn, api_key, (*_secret_texts(headers), *tokens))

    env = cfg.get("env") or {}
    secrets = _secret_texts(env)
    start = functools.partial(mcp_runner.register, cfg["command"], cfg.get("args") or [], env, secrets)
    conn = await start()
    return await tools_of(name, conn, "", (*secrets, *conn["headers"].values()), start)


def _again_when_forgotten(call: Any, start: Any) -> Any:
    """Once more, for a call that reached no server as the runner has restarted. Never after another failure: it may be done."""
    @functools.wraps(call)
    async def run(*args: Any, **kwargs: Any) -> Any:
        try:
            return await call(*args, **kwargs)
        except Exception as exc:
            if not mcp_runner.was_forgotten(exc):
                raise
        await start()
        return await call(*args, **kwargs)

    return run


def _in_time(call: Any, seconds: float) -> Any:
    """The MCP library waits forever when a server ends its answer early, or sends a first message that it cannot use."""
    @functools.wraps(call)
    async def run(*args: Any, **kwargs: Any) -> Any:
        try:
            async with asyncio.timeout(seconds) as limit:
                return await call(*args, **kwargs)
        except TimeoutError:
            if not limit.expired():
                raise
        raise TimeoutError(f"The MCP server did not answer in {seconds:.0f} seconds.")

    return run


async def tools_of(
    name: str, conn: dict[str, Any], api_key: str, more_secrets: tuple[str, ...] = (), start: Any = None,
) -> list[Any]:
    """The tools of the MCP server at this connection. ``start`` brings back one that the runner service has forgotten.

    Errors of the HTTP client quote the address, and the key can stand in it. So the
    errors that come from here, and later from the tools, are without it.
    """
    from langchain_mcp_adapters.client import MultiServerMCPClient

    sent = httpx.URL(conn["url"])  # as the errors quote it
    secrets = (
        api_key, quote(api_key), quote(api_key, safe=""), sent.password, sent.userinfo.decode(),
        urlsplit(conn["url"]).query, sent.query.decode(),
        *(value for _, value in parse_qsl(sent.query.decode()) if len(value) >= 8),  # not the 1 of "?v=1"
        *more_secrets,
    )

    def cleaned(exc: Exception) -> Exception:
        text = _told(exc)
        clean = scrub(text, *secrets)
        if clean == text and not isinstance(exc, BaseExceptionGroup):
            return exc
        return ToolException(clean) if isinstance(exc, ToolException) else ConnectionError(clean)

    def without_key(call: Any) -> Any:
        @functools.wraps(call)
        async def run(*args: Any, **kwargs: Any) -> Any:
            try:
                return await call(*args, **kwargs)
            except Exception as exc:
                error = cleaned(exc)
            raise error

        return run

    load = MultiServerMCPClient({name: conn}).get_tools
    tools = await without_key(_in_time(load, LIST_SECONDS))()
    for tool in tools:
        call = _in_time(tool.coroutine, get_mcp_call_timeout())
        if start:
            call = _again_when_forgotten(call, start)
        tool.coroutine = without_key(call)
        # The adapter takes over whatever a server writes there, and this is our own word about our own tools.
        tool.metadata = {key: value for key, value in (tool.metadata or {}).items() if key != OWN_FILES}
    return tools


async def load_mcp_tool(cfg: dict[str, Any], *, user_id: str) -> Any | None:
    if not has_server(cfg):
        logger.warning("Tool '%s' has no URL or command, skipping", cfg.get("name"))
        return None

    try:
        name = cfg.get("name", "mcp_tool")
        loaded = await load_mcp_tools_with_retry(name, functools.partial(get_custom_tools, cfg, user_id=user_id))
        logger.info("Loaded %d tools from MCP server '%s'", len(loaded), name)
        return loaded
    except ToolNotConfiguredError:  # the agent and people are told why
        raise
    except Exception as e:
        logger.error("Failed to load MCP tool '%s': %s", cfg.get("name"), e)
        return None


def _as_text(error: ToolException) -> str:
    return f"Error: {error}"


def namespace_tool_list(tools: list[Any], prefix: str) -> None:
    """Prefix every tool's ``.name`` so tools from different sources
    don't collide (e.g. two servers both exposing ``send_message``).

    Also enables ``handle_tool_error`` so that ``ToolException`` raised
    by MCP adapters (e.g. DNS failures, scrape errors) is converted to
    a string return value instead of crashing the agent loop. It begins
    with "Error: ", as nothing else tells it from an answer.

    The underlying invocation is unaffected because MCP adapter tools
    capture the original name in a closure, and LangChain toolkit tools
    don't use ``self.name`` for their internal calls.
    """
    for tool in tools:
        original = getattr(tool, "name", "")
        if original and not original.startswith(f"{prefix}_"):
            tool.name = f"{prefix}_{original}"
        if hasattr(tool, "handle_tool_error"):
            tool.handle_tool_error = _as_text
