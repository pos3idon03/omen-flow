"""Tool management: loading MCP and native tools at runtime."""

import asyncio
import json
import os
from contextlib import AsyncExitStack
from typing import Any
from urllib.parse import urlencode

from app.dal import tool_dal
from app.models.enums import ToolType
from app.utils.config import get_env_int
from app.utils.logger import get_logger

logger = get_logger(__name__)

MCP_SESSION_INIT_TIMEOUT: int = get_env_int("MCP_SESSION_INIT_TIMEOUT", 30)
MCP_SESSION_INIT_RETRIES: int = get_env_int("MCP_SESSION_INIT_RETRIES", 2)
MCP_TOOL_LOAD_RETRIES: int = get_env_int("MCP_TOOL_LOAD_RETRIES", 3)
MCP_TOOL_LOAD_RETRY_DELAY: float = float(os.environ.get("MCP_TOOL_LOAD_RETRY_DELAY", "1.0"))

BUILTIN_LOADERS: dict[str, Any] = {}

MCP_INTERNAL_API_KEY: str = os.environ.get("MCP_INTERNAL_API_KEY", "")

INTERNAL_MCP_KEYS = frozenset({
    "drawio", "firecrawl", "playwright", "mydata",
    "excel", "markitdown", "word", "powerpoint", "pdf",
    "skyvern", "yahoo_finance", "browser_use",
})


def _internal_mcp_headers() -> dict[str, str]:
    """Return auth headers for internal MCP service calls."""
    if MCP_INTERNAL_API_KEY:
        return {"x-mcp-api-key": MCP_INTERNAL_API_KEY}
    return {}


async def _load_mcp_tools_with_retry(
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


def _skyvern_llm_headers(llm_config: dict[str, Any] | None) -> dict[str, str]:
    """Convert a resolved ``llm_config`` into ``x-llm-*`` headers for Skyvern.

    These headers are read by the mcp-skyvern proxy and translated into
    Skyvern-compatible LLM override parameters so each agent node can use
    a different model through the same Skyvern instance.

    When the API key is a multi-line value or exceeds 512 characters, it is
    Base64-encoded and sent as ``x-llm-api-key-b64`` instead of
    ``x-llm-api-key`` so it doesn't violate HTTP header rules.
    The mcp-skyvern proxy's ``LLMOverrideMiddleware`` knows to decode it.
    """
    if not llm_config:
        return {}
    llm_ref = llm_config.get("llm", {})
    if not isinstance(llm_ref, dict):
        llm_ref = {}
    headers: dict[str, str] = {}
    vendor = llm_ref.get("vendor_name") or llm_config.get("vendor_name", "")
    model = llm_ref.get("name") or llm_config.get("name", "")
    api_key = llm_config.get("api_key", "")
    base_url = llm_config.get("base_url", "")
    if vendor:
        headers["x-llm-vendor"] = vendor
    if model:
        headers["x-llm-model"] = model
    if api_key:
        if "\n" in api_key or len(api_key) > 512:
            import base64
            headers["x-llm-api-key-b64"] = base64.b64encode(api_key.encode()).decode()
        else:
            headers["x-llm-api-key"] = api_key
    if base_url:
        headers["x-llm-base-url"] = base_url
    return headers


DRAWIO_MCP_URL = os.environ.get(
    "DRAWIO_MCP_URL", "http://mcp-drawio:8018"
)
FIRECRAWL_MCP_URL = os.environ.get(
    "FIRECRAWL_MCP_URL", "http://mcp-firecrawl:3000"
)
PLAYWRIGHT_MCP_URL = os.environ.get(
    "PLAYWRIGHT_MCP_URL", "http://mcp-playwright:8021"
)
MYDATA_MCP_URL = os.environ.get(
    "MYDATA_MCP_URL", "http://mcp-mydata:8022"
)
EXCEL_MCP_URL = os.environ.get(
    "EXCEL_MCP_URL", "http://mcp-excel:8023"
)
MARKITDOWN_MCP_URL = os.environ.get(
    "MARKITDOWN_MCP_URL", "http://mcp-markitdown:8024"
)
WORD_MCP_URL = os.environ.get(
    "WORD_MCP_URL", "http://mcp-word:8025"
)
POWERPOINT_MCP_URL = os.environ.get(
    "POWERPOINT_MCP_URL", "http://mcp-powerpoint:8026"
)
PDF_MCP_URL = os.environ.get(
    "PDF_MCP_URL", "http://mcp-pdf:8027"
)
SKYVERN_MCP_URL = os.environ.get(
    "SKYVERN_MCP_URL", "http://mcp-skyvern:8028"
)
YAHOO_FINANCE_MCP_URL = os.environ.get(
    "YAHOO_FINANCE_MCP_URL", "http://mcp-yahoo-finance:8029"
)
BROWSER_USE_MCP_URL = os.environ.get(
    "BROWSER_USE_MCP_URL", "http://browser-use:8031"
)
MERMAID_CHART_MCP_URL = os.environ.get(
    "MERMAID_CHART_MCP_URL", "https://mcp.mermaidchart.com/mcp"
)
NANGO_SERVER_URL = os.environ.get(
    "NANGO_SERVER_URL", "http://nango-server:3003"
)
SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://searxng:8080")

REMOTE_MCP_SERVERS: dict[str, str] = {
    "alphavantage": "https://mcp.alphavantage.co/mcp",
    "tavily_search": "https://mcp.tavily.com/mcp/",
    "drawio": f"{DRAWIO_MCP_URL}/mcp",
    "firecrawl": f"{FIRECRAWL_MCP_URL}/mcp",
    "todoist": "https://ai.todoist.net/mcp",
    "slidespeak": "https://mcp.slidespeak.co/mcp",
    "canva": "https://mcp.canva.com/mcp",
    "alai": "https://slides-api.getalai.com/mcp/",
    "playwright": f"{PLAYWRIGHT_MCP_URL}/mcp",
    "excel": f"{EXCEL_MCP_URL}/mcp",
    "mydata": f"{MYDATA_MCP_URL}/mcp",
    "stripe": "https://mcp.stripe.com",
    "mermaid_chart": MERMAID_CHART_MCP_URL,
    "markitdown": f"{MARKITDOWN_MCP_URL}/mcp",
    "word": f"{WORD_MCP_URL}/mcp",
    "powerpoint": f"{POWERPOINT_MCP_URL}/mcp",
    "pdf": f"{PDF_MCP_URL}/mcp",
    "skyvern": f"{SKYVERN_MCP_URL}/mcp",
    "semgrep": "https://mcp.semgrep.ai/mcp",
    "yahoo_finance": f"{YAHOO_FINANCE_MCP_URL}/mcp",
    "browser_use": f"{BROWSER_USE_MCP_URL}/mcp",
}


LIBRARY_TOOL_KEYS = frozenset({
    "google_search", "google_maps", "url_context", "code_execution",
})

OAUTH_SOURCE_TOOLS = frozenset({
    "nango_slack_toolkit",
    "nango_gmail_toolkit",
    "nango_google_calendar_toolkit",
    "nango_github_toolkit",
    "nango_outlook_toolkit",
    "nango_linkedin_toolkit",
    "nango_google_drive_toolkit",
    "nango_google_sheets_toolkit",
    "nango_google_docs_toolkit",
    "nango_google_slides_toolkit",
    "nango_asana_toolkit",
    "nango_telegram_toolkit",
    "nango_salesforce_toolkit",
    "nango_instagram_toolkit",
    "nango_zendesk_toolkit",
    "nango_facebook_toolkit",
    "nango_notion_toolkit",
    "nango_confluence_toolkit",
    "nango_whatsapp_toolkit",
    "nango_gitlab_toolkit",
    "nango_twitter_toolkit",
    "nango_personio_recruiting_toolkit",
    "nango_sap_s4hana_toolkit",
    "nango_mailchimp_toolkit",
    "nango_linkedin_org_toolkit",
    "nango_atlassian_toolkit",
    "nango_linear_toolkit",
    "nango_figma_toolkit",
    "nango_paypal_toolkit",
    "nango_square_toolkit",
    "canva_toolkit",
})

_PLAYWRIGHT_INSTRUCTIONS = (
    "BROWSER INTERACTION PROTOCOL:\n"
    "1. Start each step with playwright_browser_snapshot. "
    "If the page is still loading or changing, wait briefly and snapshot again.\n"
    "2. Before any click/type/select action, confirm the target element is present in the latest snapshot "
    "and appears actionable (interactive role, not hidden/disabled, and likely visible in current viewport).\n"
    "3. If the element is not visible or may be off-screen, scroll to the relevant section first, "
    "then take a fresh snapshot before interacting.\n"
    "4. Focus only on the target section and interactive elements (textbox, button, combobox, link). "
    "Do NOT enumerate the entire page tree.\n"
    "5. Fill form fields ONE AT A TIME using type/fill. For combobox/dropdowns, use select_option "
    "with the intended value directly instead of listing all options.\n"
    "6. After each critical action (submit, navigation trigger, modal open, tab change), "
    "take a verification snapshot and confirm the expected outcome (text, state change, or URL change).\n"
    "7. On failure, do a short stabilize wait, then refresh snapshot and retry with new refs. "
    "Do NOT reuse stale refs.\n"
    "8. STATELESS OBSERVATION: Do NOT refer to element refs from previous turns. "
    "Every action must be based strictly on the most recent playwright_browser_snapshot "
    "output. If a ref is not in the latest snapshot, re-scan the page before acting. "
    "Never assume page state from memory."
)

PERSISTENT_SESSION_TOOLKITS = frozenset({"playwright_toolkit"})


class PersistentMCPSession:
    """Manages a long-lived MCP session so that stateful tools (e.g. Playwright)
    share a single browser context across multiple tool calls."""

    def __init__(self, server_name: str, connection: dict[str, Any]) -> None:
        self._server_name = server_name
        self._connection = connection
        self._exit_stack: AsyncExitStack | None = None
        self._session: Any | None = None
        self.tools: list[Any] = []

    async def _try_start(self, timeout: int) -> list[Any]:
        """Single attempt to create a session and load tools with a timeout."""
        from langchain_mcp_adapters.sessions import create_session
        from langchain_mcp_adapters.tools import load_mcp_tools

        self._exit_stack = AsyncExitStack()
        self._session = await self._exit_stack.enter_async_context(
            create_session(self._connection)
        )
        await asyncio.wait_for(
            self._session.initialize(), timeout=timeout,
        )
        self.tools = await asyncio.wait_for(
            load_mcp_tools(self._session), timeout=timeout,
        )
        _namespace_tool_list(self.tools, self._server_name)
        return self.tools

    async def start(
        self,
        *,
        timeout: int = MCP_SESSION_INIT_TIMEOUT,
        retries: int = MCP_SESSION_INIT_RETRIES,
    ) -> list[Any]:
        last_exc: BaseException | None = None
        for attempt in range(1, retries + 1):
            try:
                tools = await self._try_start(timeout)
                logger.info(
                    "Persistent MCP session started for '%s' — %d tools loaded (attempt %d)",
                    self._server_name, len(tools), attempt,
                )
                return tools
            except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
                last_exc = exc
                logger.warning(
                    "Persistent MCP session init for '%s' timed out / cancelled "
                    "(attempt %d/%d, timeout=%ds): %s",
                    self._server_name, attempt, retries, timeout, exc,
                )
                await self._cleanup_after_failure()
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Persistent MCP session init for '%s' failed "
                    "(attempt %d/%d): %s",
                    self._server_name, attempt, retries, exc,
                )
                await self._cleanup_after_failure()

        raise ConnectionError(
            f"Failed to start persistent MCP session '{self._server_name}' "
            f"after {retries} attempt(s): {last_exc}"
        ) from last_exc

    async def _cleanup_after_failure(self) -> None:
        """Tear down partial resources so the next retry starts clean."""
        if self._exit_stack:
            try:
                await self._exit_stack.aclose()
            except Exception:
                pass
        self._exit_stack = None
        self._session = None
        self.tools = []

    async def stop(self) -> None:
        if self._exit_stack:
            try:
                await self._exit_stack.aclose()
            except Exception as exc:
                logger.warning(
                    "Error closing persistent session '%s': %s",
                    self._server_name, exc,
                )
            finally:
                self._exit_stack = None
                self._session = None
                self.tools = []
                logger.info("Persistent MCP session closed for '%s'", self._server_name)


async def create_persistent_playwright_session() -> PersistentMCPSession:
    """Create a persistent MCP session for Playwright that keeps the browser
    alive across tool calls within a single agent execution."""
    url = REMOTE_MCP_SERVERS["playwright"]
    connection: dict[str, Any] = {"url": url, "transport": "streamable_http"}
    headers = _internal_mcp_headers()
    if headers:
        connection["headers"] = headers
    return PersistentMCPSession("playwright", connection)


def _register_builtin_loaders() -> None:
    """Lazily populate the registry so imports happen only once."""
    if BUILTIN_LOADERS:
        return
    BUILTIN_LOADERS["tavily_search"] = _load_tavily_tool
    BUILTIN_LOADERS["nango_outlook_toolkit"] = _load_nango_outlook_toolkit
    BUILTIN_LOADERS["alphavantage"] = _load_alphavantage_tool
    BUILTIN_LOADERS["nango_telegram_toolkit"] = _load_nango_telegram_toolkit
    BUILTIN_LOADERS["drawio_toolkit"] = _load_drawio_toolkit
    BUILTIN_LOADERS["nango_facebook_toolkit"] = _load_nango_facebook_toolkit
    BUILTIN_LOADERS["firecrawl_toolkit"] = _load_firecrawl_toolkit
    BUILTIN_LOADERS["todoist_toolkit"] = _load_todoist_toolkit
    BUILTIN_LOADERS["nango_slack_toolkit"] = _load_nango_slack_toolkit
    BUILTIN_LOADERS["nango_github_toolkit"] = _load_nango_github_toolkit
    BUILTIN_LOADERS["slidespeak_toolkit"] = _load_slidespeak_toolkit
    BUILTIN_LOADERS["canva_toolkit"] = _load_canva_toolkit
    BUILTIN_LOADERS["alai_toolkit"] = _load_alai_toolkit
    BUILTIN_LOADERS["nango_salesforce_toolkit"] = _load_nango_salesforce_toolkit
    BUILTIN_LOADERS["nango_jira_toolkit"] = _load_nango_jira_toolkit
    BUILTIN_LOADERS["openweathermap"] = _load_openweathermap_tool
    BUILTIN_LOADERS["nango_google_drive_toolkit"] = _load_nango_google_drive_toolkit
    BUILTIN_LOADERS["nango_google_sheets_toolkit"] = _load_nango_google_sheets_toolkit
    BUILTIN_LOADERS["nango_google_docs_toolkit"] = _load_nango_google_docs_toolkit
    BUILTIN_LOADERS["nango_google_slides_toolkit"] = _load_nango_google_slides_toolkit
    BUILTIN_LOADERS["google_search"] = _load_google_search
    BUILTIN_LOADERS["google_maps"] = _load_google_maps
    BUILTIN_LOADERS["url_context"] = _load_url_context
    BUILTIN_LOADERS["code_execution"] = _load_code_execution
    BUILTIN_LOADERS["sandbox_toolkit"] = _load_sandbox_toolkit
    BUILTIN_LOADERS["nango_linkedin_toolkit"] = _load_nango_linkedin_toolkit
    BUILTIN_LOADERS["playwright_toolkit"] = _load_playwright_toolkit
    BUILTIN_LOADERS["mydata_toolkit"] = _load_mydata_toolkit
    BUILTIN_LOADERS["mermaid_chart_toolkit"] = _load_mermaid_chart_toolkit
    BUILTIN_LOADERS["excel_toolkit"] = _load_excel_toolkit
    BUILTIN_LOADERS["markitdown_toolkit"] = _load_markitdown_toolkit
    BUILTIN_LOADERS["word_toolkit"] = _load_word_toolkit
    BUILTIN_LOADERS["powerpoint_toolkit"] = _load_powerpoint_toolkit
    BUILTIN_LOADERS["pdf_toolkit"] = _load_pdf_toolkit
    BUILTIN_LOADERS["skyvern_toolkit"] = _load_skyvern_toolkit
    BUILTIN_LOADERS["browser_use_toolkit"] = _load_browser_use_toolkit
    BUILTIN_LOADERS["file_download_toolkit"] = _load_file_download_toolkit
    BUILTIN_LOADERS["nango_google_calendar_toolkit"] = _load_nango_google_calendar_toolkit
    BUILTIN_LOADERS["nango_gmail_toolkit"] = _load_nango_gmail_toolkit
    BUILTIN_LOADERS["nango_asana_toolkit"] = _load_nango_asana_toolkit
    BUILTIN_LOADERS["nango_instagram_toolkit"] = _load_nango_instagram_toolkit
    BUILTIN_LOADERS["nango_zendesk_toolkit"] = _load_nango_zendesk_toolkit
    BUILTIN_LOADERS["nango_notion_toolkit"] = _load_nango_notion_toolkit
    BUILTIN_LOADERS["nango_mailchimp_toolkit"] = _load_nango_mailchimp_toolkit
    BUILTIN_LOADERS["nango_confluence_toolkit"] = _load_nango_confluence_toolkit
    BUILTIN_LOADERS["nango_twitter_toolkit"] = _load_nango_twitter_toolkit
    BUILTIN_LOADERS["nango_whatsapp_toolkit"] = _load_nango_whatsapp_toolkit
    BUILTIN_LOADERS["nango_gitlab_toolkit"] = _load_nango_gitlab_toolkit
    BUILTIN_LOADERS["nango_personio_recruiting_toolkit"] = _load_nango_personio_recruiting_toolkit
    BUILTIN_LOADERS["nango_sap_s4hana_toolkit"] = _load_nango_sap_s4hana_toolkit
    BUILTIN_LOADERS["nango_linkedin_org_toolkit"] = _load_nango_linkedin_org_toolkit
    BUILTIN_LOADERS["nango_atlassian_toolkit"] = _load_nango_atlassian_toolkit
    BUILTIN_LOADERS["nango_linear_toolkit"] = _load_nango_linear_toolkit
    BUILTIN_LOADERS["nango_figma_toolkit"] = _load_nango_figma_toolkit
    BUILTIN_LOADERS["nango_paypal_toolkit"] = _load_nango_paypal_toolkit
    BUILTIN_LOADERS["nango_square_toolkit"] = _load_nango_square_toolkit
    BUILTIN_LOADERS["semgrep_toolkit"] = _load_semgrep_toolkit
    BUILTIN_LOADERS["searxng_search"] = _load_searxng_search
    BUILTIN_LOADERS["searxng_academic_search"] = _load_searxng_academic_search
    BUILTIN_LOADERS["searxng_news_search"] = _load_searxng_news_search
    BUILTIN_LOADERS["searxng_image_search"] = _load_searxng_image_search
    BUILTIN_LOADERS["searxng_discussion_search"] = _load_searxng_discussion_search
    BUILTIN_LOADERS["yahoo_finance_toolkit"] = _load_yahoo_finance_toolkit
    BUILTIN_LOADERS["stripe_toolkit"] = _load_stripe_toolkit


async def get_tools_for_node(
    tool_refs: list[Any],
) -> list[Any]:
    """Load LangChain-compatible tool objects.

    Accepts either a list of tool-ID strings (from the frontend)
    or a list of config dicts (legacy path).
    """
    configs = await _resolve_tool_refs(tool_refs)
    tools: list[Any] = []
    for cfg in configs:
        tool = await _load_tool_from_config(cfg)
        if tool:
            tools.append(tool)
    return tools


async def get_tools_and_instructions_for_node(
    tool_refs: list[Any],
    tool_configs: dict[str, Any] | None = None,
    *,
    skip_persistent: bool = False,
    llm_config: dict[str, Any] | None = None,
) -> tuple[list[Any], list[str], list[dict[str, str]], dict[str, str]]:
    """Load tools and collect their instruction texts.

    *tool_configs* is an optional mapping of ``tool_id -> per-tool config``
    set by the user in the node modal (bot tokens, default recipients, etc.).
    These are merged into the instruction text so the LLM knows how to
    use the tool correctly.

    When *skip_persistent* is ``True``, tools belonging to
    ``PERSISTENT_SESSION_TOOLKITS`` are **not** loaded (their instructions
    and metadata are still collected).  The caller is expected to create a
    persistent MCP session at execution time and inject those tools
    separately.

    *llm_config*, when provided, carries the resolved LLM configuration of the
    calling agent node (vendor, model, API key).  Tools that run their own LLM
    internally (e.g. Skyvern) can use this to match the node's model.

    Returns ``(raw_tools, instructions, tool_metadata, tool_name_to_skill_id)``
    where *tool_metadata* is a list of dicts with keys ``name``, ``description``,
    ``instructions``, and ``tool_id``; *tool_name_to_skill_id* maps each loaded
    LangChain tool name back to the parent skill UUID.
    """
    tool_configs = tool_configs or {}
    configs = await _resolve_tool_refs(tool_refs)
    tools: list[Any] = []
    instructions: list[str] = []
    tool_metadata: list[dict[str, str]] = []
    tool_name_to_skill_id: dict[str, str] = {}
    failed_sources: list[str] = []

    for cfg in configs:
        skill_id = str(cfg.get("id", ""))
        source = cfg.get("source_tool", "")
        is_skipped_persistent = skip_persistent and source in PERSISTENT_SESSION_TOOLKITS
        is_oauth_placeholder = source in OAUTH_SOURCE_TOOLS
        tool = await _load_tool_from_config(
            cfg, skip_persistent=skip_persistent, llm_config=llm_config,
        )
        if tool:
            tools.append(tool)
            _record_tool_name_mapping(tool, skill_id, tool_name_to_skill_id)
        elif not is_skipped_persistent and not is_oauth_placeholder and source:
            failed_sources.append(source)

        instr = cfg.get("instructions", "").strip()

        if cfg.get("source_tool") == "playwright_toolkit":
            instr = f"{_PLAYWRIGHT_INSTRUCTIONS}\n{instr}" if instr else _PLAYWRIGHT_INSTRUCTIONS

        if instr:
            instructions.append(instr)

        per_tool = tool_configs.get(skill_id, {})
        extra = ""
        if per_tool:
            extra = _build_per_tool_instructions(cfg, per_tool)
            if extra:
                instructions.append(extra)

        combined_instructions = "\n".join(
            part for part in [instr, extra] if part
        )
        # Prefer DB-stored reference/summary; fall back to JSON files
        from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
        builtin = BUILTIN_BY_SOURCE.get(source, {})

        reference_text = cfg.get("reference") or builtin.get("reference", "")
        if isinstance(reference_text, list):
            reference_text = "\n".join(reference_text)

        summary_text = cfg.get("summary") or builtin.get("summary", "")

        tool_metadata.append({
            "tool_id": skill_id,
            "name": cfg.get("name", ""),
            "summary": summary_text,
            "description": cfg.get("description", ""),
            "instructions": combined_instructions,
            "reference": reference_text,
            "source_tool": cfg.get("source_tool", ""),
        })

    if failed_sources:
        logger.warning(
            "Tool loading completed with %d failed source(s): %s",
            len(failed_sources), ", ".join(failed_sources),
        )

    return tools, instructions, tool_metadata, tool_name_to_skill_id, failed_sources


async def detect_persistent_session_sources(
    tool_refs: list[Any],
) -> set[str]:
    """Return the set of ``source_tool`` values in *tool_refs* that require
    persistent MCP sessions (e.g. ``{"playwright_toolkit"}``)."""
    configs = await _resolve_tool_refs(tool_refs)
    return {
        cfg["source_tool"]
        for cfg in configs
        if cfg.get("source_tool") in PERSISTENT_SESSION_TOOLKITS
    }


def _record_tool_name_mapping(
    tool: Any,
    skill_id: str,
    mapping: dict[str, str],
) -> None:
    """Record which loaded tool names came from a given skill ID."""
    if isinstance(tool, list):
        for t in tool:
            _record_tool_name_mapping(t, skill_id, mapping)
    elif isinstance(tool, dict):
        for key in tool:
            mapping[key] = skill_id
    else:
        name = getattr(tool, "name", "")
        if name:
            mapping[name] = skill_id


async def _resolve_tool_refs(
    refs: list[Any],
) -> list[dict[str, Any]]:
    """Convert a mixed list of IDs / dicts into full config dicts."""
    ids_to_fetch: list[str] = []
    direct_configs: list[dict[str, Any]] = []

    for ref in refs:
        if isinstance(ref, str):
            ids_to_fetch.append(ref)
        elif isinstance(ref, dict):
            direct_configs.append(ref)

    fetched = await tool_dal.get_tools_by_ids(ids_to_fetch)
    return fetched + direct_configs


async def _load_tool_from_config(
    cfg: dict[str, Any],
    *,
    skip_persistent: bool = False,
    llm_config: dict[str, Any] | None = None,
) -> Any | None:
    source = cfg.get("source_tool", "")
    if skip_persistent and source in PERSISTENT_SESSION_TOOLKITS:
        return None

    tool_type = cfg.get("tool_type", ToolType.MCP)
    if tool_type in (ToolType.LANGCHAIN, "langchain", ToolType.LIBRARY, "library", ToolType.NANGO, "nango"):
        return await _load_builtin_tool(cfg, llm_config=llm_config)
    _register_builtin_loaders()
    if source and source in BUILTIN_LOADERS:
        return await _load_builtin_tool(cfg, llm_config=llm_config)
    return await _load_mcp_tool(cfg)


_LLM_AWARE_TOOLKITS = frozenset({"skyvern_toolkit", "browser_use_toolkit"})


async def _load_builtin_tool(
    cfg: dict[str, Any],
    *,
    llm_config: dict[str, Any] | None = None,
) -> Any | None:
    _register_builtin_loaders()
    source = cfg.get("source_tool", "")
    loader = BUILTIN_LOADERS.get(source)
    if not loader:
        logger.warning("No builtin loader for source_tool='%s'", source)
        return None
    if llm_config and source in _LLM_AWARE_TOOLKITS:
        cfg = {**cfg, "_llm_config": llm_config}
    return await loader(cfg)


def _tavily_mcp_url_with_key(api_key: str) -> str:
    """Remote Tavily MCP URL with API key in the query string (documented form).

    See https://docs.tavily.com/documentation/mcp — ``?tavilyApiKey=...``.
    """
    base = REMOTE_MCP_SERVERS["tavily_search"].rstrip("/") + "/"
    return f"{base}?{urlencode({'tavilyApiKey': api_key})}"


async def _load_tavily_tool(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Tavily remote MCP server."""
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("Tavily tool has no API key, skipping")
        return None
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({
            "tavily": {
                "url": _tavily_mcp_url_with_key(api_key),
                "transport": "streamable_http",
            },
        })
        loaded = await client.get_tools()
        _namespace_tool_list(loaded, "tavily")
        logger.info("Loaded %d tools from Tavily MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Tavily tools: %s", e)
        return None


async def _load_nango_google_calendar_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Google Calendar toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_gcal``).  This returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Google Calendar toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_gmail_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Gmail toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_gmail``).  This returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Gmail toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_google_drive_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Google Drive toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_gdrive``).  This returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Google Drive toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_google_sheets_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Google Sheets toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_gsheets``).  This returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Google Sheets toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_google_docs_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Google Docs toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_gdocs``).  This returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Google Docs toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_google_slides_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Google Slides toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_gslides``).  This returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Google Slides toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_outlook_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Outlook toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_outlook``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Outlook toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_alphavantage_tool(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Alpha Vantage remote MCP server."""
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("Alpha Vantage tool has no API key, skipping")
        return None

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        base_url = REMOTE_MCP_SERVERS["alphavantage"]
        url = _build_mcp_url(base_url, api_key)
        client = MultiServerMCPClient({
            "alphavantage": {"url": url, "transport": "streamable_http"},
        })
        loaded = await client.get_tools()
        logger.info("Loaded %d tools from Alpha Vantage MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Alpha Vantage tools: %s", e)
        return None


async def _load_stripe_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Stripe remote MCP server."""
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("Stripe toolkit has no API key, skipping")
        return None

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        base_url = REMOTE_MCP_SERVERS["stripe"]
        conn = _build_mcp_connection(base_url, api_key, auth_method="bearer")
        client = MultiServerMCPClient({"stripe": conn})
        loaded = await client.get_tools()
        logger.info("Loaded %d tools from Stripe MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Stripe tools: %s", e)
        return None


async def _load_nango_telegram_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Telegram toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_telegram``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Telegram toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_drawio_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Draw.io MCP service."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["drawio"]
        headers = _internal_mcp_headers()

        async def _connect() -> list[Any]:
            conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
            if headers:
                conn["headers"] = headers
            client = MultiServerMCPClient({"drawio": conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("drawio", _connect)
        _namespace_tool_list(loaded, "drawio")
        logger.info("Loaded %d tools from Draw.io MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Draw.io toolkit: %s", e)
        return None


async def _load_playwright_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Playwright MCP service."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["playwright"]
        headers = _internal_mcp_headers()

        async def _connect() -> list[Any]:
            conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
            if headers:
                conn["headers"] = headers
            client = MultiServerMCPClient({"playwright": conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("playwright", _connect)
        _namespace_tool_list(loaded, "playwright")
        logger.info("Loaded %d tools from Playwright MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Playwright toolkit: %s", e)
        return None


async def _load_mydata_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the myDATA Gov MCP service.

    Credentials (user_id, subscription_key) are stored as JSON in api_key
    and forwarded as HTTP headers to the MCP server on each request.
    """
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("myDATA toolkit has no credentials, skipping")
        return None

    try:
        creds = json.loads(api_key)
        user_id = creds.get("user_id", "")
        subscription_key = creds.get("subscription_key", "")
        if not user_id or not subscription_key:
            logger.warning("myDATA credentials incomplete, skipping")
            return None

        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["mydata"]
        headers = {
            "x-mydata-user-id": user_id,
            "x-mydata-subscription-key": subscription_key,
            **_internal_mcp_headers(),
        }

        async def _connect() -> list[Any]:
            client = MultiServerMCPClient({
                "mydata": {
                    "url": url,
                    "transport": "streamable_http",
                    "headers": headers,
                },
            })
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("mydata", _connect)
        _namespace_tool_list(loaded, "mydata")
        logger.info("Loaded %d tools from myDATA MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load myDATA toolkit: %s", e)
        return None


async def _load_nango_facebook_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Facebook (Meta Ads) toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_facebook``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Facebook toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_twitter_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Twitter / X toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_twitter``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Twitter toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_whatsapp_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango WhatsApp Business toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_whatsapp``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango WhatsApp Business toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_gitlab_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango GitLab toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_gitlab``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango GitLab toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_onedrive_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango OneDrive Personal toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_onedrive``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango OneDrive toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_personio_recruiting_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Personio Recruiting toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_personio_recruiting``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Personio Recruiting toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_sap_s4hana_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango SAP S/4HANA toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_sap_s4hana``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango SAP S/4HANA toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_firecrawl_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Firecrawl MCP service."""
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("Firecrawl toolkit has no API key, skipping")
        return None

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["firecrawl"]
        headers = {"Authorization": f"Bearer {api_key}", **_internal_mcp_headers()}

        async def _connect() -> list[Any]:
            client = MultiServerMCPClient({
                "firecrawl": {
                    "url": url,
                    "transport": "streamable_http",
                    "headers": headers,
                },
            })
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("firecrawl", _connect)
        _namespace_tool_list(loaded, "firecrawl")
        logger.info("Loaded %d tools from Firecrawl MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Firecrawl toolkit: %s", e)
        return None


async def _load_slidespeak_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the SlideSpeak remote MCP server."""
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("SlideSpeak toolkit has no API key, skipping")
        return None

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["slidespeak"]
        client = MultiServerMCPClient({
            "slidespeak": {
                "url": url,
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {api_key}"},
            },
        })
        loaded = await client.get_tools()
        _namespace_tool_list(loaded, "slidespeak")
        logger.info("Loaded %d tools from SlideSpeak MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load SlideSpeak toolkit: %s", e)
        return None


async def _load_canva_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Canva toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_canva``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Canva toolkit requires per-user OAuth connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_alai_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Alai remote MCP server."""
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("Alai toolkit has no API key, skipping")
        return None

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["alai"]
        client = MultiServerMCPClient({
            "alai": {
                "url": url,
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {api_key}"},
            },
        })
        loaded = await client.get_tools()
        _namespace_tool_list(loaded, "alai")
        logger.info("Loaded %d tools from Alai MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Alai toolkit: %s", e)
        return None


async def _load_mermaid_chart_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Mermaid Chart remote MCP server."""
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("Mermaid Chart toolkit has no API key, skipping")
        return None

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["mermaid_chart"]
        client = MultiServerMCPClient({
            "mermaid_chart": {
                "url": url,
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {api_key}"},
            },
        })
        loaded = await client.get_tools()
        _namespace_tool_list(loaded, "mermaid_chart")
        logger.info("Loaded %d tools from Mermaid Chart MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Mermaid Chart toolkit: %s", e)
        return None


async def _load_excel_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Excel MCP service."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["excel"]
        headers = _internal_mcp_headers()

        async def _connect() -> list[Any]:
            conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
            if headers:
                conn["headers"] = headers
            client = MultiServerMCPClient({"excel": conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("excel", _connect)
        _namespace_tool_list(loaded, "excel")
        logger.info("Loaded %d tools from Excel MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Excel toolkit: %s", e)
        return None


async def _load_markitdown_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the MarkItDown MCP service."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["markitdown"]
        headers = _internal_mcp_headers()

        async def _connect() -> list[Any]:
            conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
            if headers:
                conn["headers"] = headers
            client = MultiServerMCPClient({"markitdown": conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("markitdown", _connect)
        _namespace_tool_list(loaded, "markitdown")
        logger.info("Loaded %d tools from MarkItDown MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load MarkItDown toolkit: %s", e)
        return None


async def _load_word_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Word MCP service."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["word"]
        headers = _internal_mcp_headers()

        async def _connect() -> list[Any]:
            conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
            if headers:
                conn["headers"] = headers
            client = MultiServerMCPClient({"word": conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("word", _connect)
        _namespace_tool_list(loaded, "word")
        logger.info("Loaded %d tools from Word MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Word toolkit: %s", e)
        return None


async def _load_powerpoint_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the PowerPoint MCP service."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["powerpoint"]
        headers = _internal_mcp_headers()

        async def _connect() -> list[Any]:
            conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
            if headers:
                conn["headers"] = headers
            client = MultiServerMCPClient({"powerpoint": conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("powerpoint", _connect)
        _namespace_tool_list(loaded, "powerpoint")
        logger.info("Loaded %d tools from PowerPoint MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load PowerPoint toolkit: %s", e)
        return None


async def _load_pdf_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the PDF MCP service."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["pdf"]
        headers = _internal_mcp_headers()

        async def _connect() -> list[Any]:
            conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
            if headers:
                conn["headers"] = headers
            client = MultiServerMCPClient({"pdf": conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("pdf", _connect)
        _namespace_tool_list(loaded, "pdf")
        logger.info("Loaded %d tools from PDF MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load PDF toolkit: %s", e)
        return None


async def _load_skyvern_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Skyvern on-premise MCP service.

    When ``cfg["_llm_config"]`` is present (injected by ``_load_builtin_tool``
    for LLM-aware toolkits), the resolved vendor/model/key are forwarded as
    ``x-llm-*`` headers so the mcp-skyvern proxy can override Skyvern's
    default LLM on a per-node basis.
    """
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["skyvern"]
        headers = {
            **_internal_mcp_headers(),
            **_skyvern_llm_headers(cfg.get("_llm_config")),
        }

        async def _connect() -> list[Any]:
            conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
            if headers:
                conn["headers"] = headers
            client = MultiServerMCPClient({"skyvern": conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("skyvern", _connect)
        _namespace_tool_list(loaded, "skyvern")
        logger.info("Loaded %d tools from Skyvern MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Skyvern toolkit: %s", e)
        return None


async def _load_browser_use_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Browser-Use on-premise MCP service.

    When ``cfg["_llm_config"]`` is present (injected by ``_load_builtin_tool``
    for LLM-aware toolkits), the resolved vendor/model/key are forwarded as
    ``x-llm-*`` headers so the browser-use proxy can configure the correct
    LangChain chat model per request.
    """
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["browser_use"]
        headers = {
            **_internal_mcp_headers(),
            **_skyvern_llm_headers(cfg.get("_llm_config")),
        }

        async def _connect() -> list[Any]:
            conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
            if headers:
                conn["headers"] = headers
            client = MultiServerMCPClient({"browser_use": conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry("browser_use", _connect)
        _namespace_tool_list(loaded, "browser_use")
        logger.info("Loaded %d tools from Browser-Use MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Browser-Use toolkit: %s", e)
        return None


async def _load_todoist_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Todoist remote MCP server."""
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("Todoist toolkit has no API token, skipping")
        return None

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["todoist"]
        client = MultiServerMCPClient({
            "todoist": {
                "url": url,
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {api_key}"},
            },
        })
        loaded = await client.get_tools()
        _namespace_tool_list(loaded, "todoist")
        logger.info("Loaded %d tools from Todoist MCP", len(loaded))
        return loaded
    except Exception as e:
        logger.error("Failed to load Todoist toolkit: %s", e)
        return None


async def _load_nango_slack_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Slack toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_slack``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Slack toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_github_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango GitHub toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_github``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango GitHub toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_salesforce_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Salesforce toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_salesforce``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Salesforce toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_jira_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Jira toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_jira``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Jira toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_openweathermap_tool(cfg: dict[str, Any]) -> Any | None:
    """Load the OpenWeatherMap tool from a plain API key."""
    api_key = cfg.get("api_key", "")
    if not api_key:
        logger.warning("OpenWeatherMap tool has no API key, skipping")
        return None

    try:
        from langchain_community.utilities import OpenWeatherMapAPIWrapper
        from langchain_core.tools import Tool

        wrapper = OpenWeatherMapAPIWrapper(openweathermap_api_key=api_key)
        tool = Tool(
            name="openweathermap",
            description=(
                "Fetch current weather data for a location. "
                "Input should be a city name, optionally with a country code "
                "(e.g. 'London,GB')."
            ),
            func=wrapper.run,
        )
        logger.info("Loaded OpenWeatherMap tool")
        return tool
    except Exception as e:
        logger.error("Failed to load OpenWeatherMap tool: %s", e)
        return None


def _format_searxng_results(results: list[dict[str, Any]]) -> str:
    """Format structured SearxNG results into a readable string with source links."""
    if not results:
        return "No search results found."

    if len(results) == 1 and "Result" in results[0]:
        return results[0]["Result"]

    parts: list[str] = []
    for i, r in enumerate(results, 1):
        title = r.get("title", "Untitled")
        snippet = r.get("snippet", "")
        link = r.get("link", "")
        lines = [f"[{i}] {title}"]
        if snippet:
            lines.append(snippet)
        if link:
            lines.append(f"Source: {link}")
        parts.append("\n".join(lines))

    return "\n\n".join(parts)


_SEARXNG_NUM_RESULTS = 15


async def _load_searxng_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG general web search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(searx_host=SEARXNG_URL)

        def _search_with_sources(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_NUM_RESULTS)
            return _format_searxng_results(raw)

        tool = Tool(
            name="searxng_search",
            description=(
                "Search the web using SearxNG, a privacy-respecting meta-search engine. "
                "Returns results with titles, snippets, and source URLs. "
                "Input should be a search query string."
            ),
            func=_search_with_sources,
        )
        logger.info("Loaded SearxNG search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG search tool: %s", e)
        return None


def _format_searxng_image_results(results: list[dict[str, Any]]) -> str:
    """Format SearxNG image results with image URLs and source pages."""
    if not results:
        return "No image results found."

    parts: list[str] = []
    for i, r in enumerate(results, 1):
        title = r.get("title", "Untitled")
        img_src = r.get("img_src", r.get("thumbnail", ""))
        link = r.get("link", r.get("url", ""))
        lines = [f"[{i}] {title}"]
        if img_src:
            lines.append(f"Image: {img_src}")
        if link:
            lines.append(f"Source: {link}")
        parts.append("\n".join(lines))

    return "\n\n".join(parts)


_SEARXNG_CATEGORY_NUM_RESULTS = 10


async def _load_searxng_academic_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG academic/science search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(
            searx_host=SEARXNG_URL,
            categories=["science"],
        )

        def _academic_search(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_CATEGORY_NUM_RESULTS)
            return _format_searxng_results(raw)

        tool = Tool(
            name="searxng_academic_search",
            description=(
                "Search academic papers and scientific literature using SearxNG. "
                "Sources include Google Scholar, arXiv, PubMed, Semantic Scholar, and Crossref. "
                "Input should be an academic or research query string."
            ),
            func=_academic_search,
        )
        logger.info("Loaded SearxNG academic search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG academic search tool: %s", e)
        return None


async def _load_searxng_news_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG news search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(
            searx_host=SEARXNG_URL,
            categories=["news"],
        )

        def _news_search(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_CATEGORY_NUM_RESULTS)
            return _format_searxng_results(raw)

        tool = Tool(
            name="searxng_news_search",
            description=(
                "Search recent news articles and current events using SearxNG. "
                "Sources include Google News, Bing News, and DuckDuckGo. "
                "Input should be a news-related query string."
            ),
            func=_news_search,
        )
        logger.info("Loaded SearxNG news search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG news search tool: %s", e)
        return None


async def _load_searxng_image_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG image search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(
            searx_host=SEARXNG_URL,
            categories=["images"],
        )

        def _image_search(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_CATEGORY_NUM_RESULTS)
            return _format_searxng_image_results(raw)

        tool = Tool(
            name="searxng_image_search",
            description=(
                "Search for images using SearxNG across Google Images, Bing Images, "
                "and DuckDuckGo Images. Returns image URLs, titles, and source pages. "
                "Input should be a descriptive image search query string."
            ),
            func=_image_search,
        )
        logger.info("Loaded SearxNG image search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG image search tool: %s", e)
        return None


async def _load_searxng_discussion_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG discussion/Q&A search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(
            searx_host=SEARXNG_URL,
            engines=["reddit", "stackoverflow"],
        )

        def _discussion_search(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_CATEGORY_NUM_RESULTS)
            return _format_searxng_results(raw)

        tool = Tool(
            name="searxng_discussion_search",
            description=(
                "Search community discussions and Q&A threads using SearxNG. "
                "Sources include Reddit and StackOverflow. "
                "Input should be a question or topic for community discussion."
            ),
            func=_discussion_search,
        )
        logger.info("Loaded SearxNG discussion search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG discussion search tool: %s", e)
        return None


async def _load_google_search(_cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a Gemini-native Google Search config dict."""
    logger.info("Loaded Google Search native tool config")
    return {"google_search": {}}


async def _load_google_maps(_cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a Gemini-native Google Maps config dict."""
    logger.info("Loaded Google Maps native tool config")
    return {"google_maps": {}}


async def _load_url_context(_cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a Gemini-native URL Context config dict."""
    logger.info("Loaded URL Context native tool config")
    return {"url_context": {}}


async def _load_code_execution(_cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a Gemini-native Code Execution config dict."""
    logger.info("Loaded Code Execution native tool config")
    return {"code_execution": {}}


async def _load_sandbox_toolkit(_cfg: dict[str, Any]) -> list[Any] | None:
    """Load sandbox CLI tools (calls the Sandbox service REST API)."""
    try:
        from app.features.tools.sandbox_tool import create_sandbox_tools
        tools, _session = create_sandbox_tools()
        logger.info("Loaded %d sandbox CLI tools", len(tools))
        return tools
    except Exception as e:
        logger.error("Failed to load sandbox toolkit: %s", e)
        return None


async def _load_nango_linkedin_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango LinkedIn toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_linkedin``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango LinkedIn toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_linkedin_org_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango LinkedIn Org toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_linkedin_org``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango LinkedIn Org toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_asana_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Asana toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_asana``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Asana toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_instagram_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Instagram toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_instagram``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Instagram toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_zendesk_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Zendesk toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_zendesk``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Zendesk toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_notion_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Notion toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_notion``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Notion toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_mailchimp_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Mailchimp toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_mailchimp``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Mailchimp toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_confluence_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Confluence toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_confluence``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Confluence toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_atlassian_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Atlassian toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_atlassian``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Atlassian toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_linear_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Linear toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_linear``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Linear toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_figma_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Figma toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_figma``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Figma toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_paypal_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango PayPal toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_paypal``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango PayPal toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_nango_square_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Placeholder loader for Nango Square toolkit.

    Actual tool loading happens via the per-user OAuth path
    (``_load_user_nango_square``).  Returns ``None`` so the toolkit
    entry is still registered but no tools are created without a user
    connection.
    """
    logger.debug(
        "Nango Square toolkit requires per-user connection; "
        "tools will be loaded at execution time via user OAuth path."
    )
    return None


async def _load_semgrep_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load Semgrep MCP tools (no auth required)."""
    from app.features.tools.semgrep_tools import build_semgrep_mcp_tools

    try:
        tools = await build_semgrep_mcp_tools()
        _namespace_tool_list(tools, "semgrep")
        logger.info("Loaded %d Semgrep MCP tools", len(tools))
        return tools
    except Exception as e:
        logger.error("Failed to load Semgrep MCP tools: %s", e)
        return None


async def _load_yahoo_finance_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load all tools from the Yahoo Finance MCP service."""
    from app.features.tools.yahoo_finance_tools import build_yahoo_finance_mcp_tools

    try:
        tools = await build_yahoo_finance_mcp_tools()
        _namespace_tool_list(tools, "yahoo_finance")
        logger.info("Loaded %d Yahoo Finance MCP tools", len(tools))
        return tools
    except Exception as e:
        logger.error("Failed to load Yahoo Finance MCP tools: %s", e)
        return None


async def _load_file_download_toolkit(_cfg: dict[str, Any]) -> list[Any] | None:
    """Load tools that upload agent-created files to Supabase and return download links."""
    try:
        from app.features.tools.file_download_tool import create_file_download_tools
        tools = create_file_download_tools()
        logger.info("Loaded %d file download tools", len(tools))
        return tools
    except Exception as e:
        logger.error("Failed to load file download toolkit: %s", e)
        return None


def is_library_tool(tool: Any) -> bool:
    """Check whether an item is a library tool config dict (e.g. Gemini-native)."""
    if not isinstance(tool, dict):
        return False
    return bool(LIBRARY_TOOL_KEYS & tool.keys())


def partition_tools(
    tools: list[Any],
) -> tuple[list[Any], list[dict[str, Any]]]:
    """Split a flat tool list into regular LangChain tools and library
    config dicts.  Returns ``(regular_tools, library_tools)``."""
    regular: list[Any] = []
    library: list[dict[str, Any]] = []
    for t in tools:
        if is_library_tool(t):
            library.append(t)
        else:
            regular.append(t)
    return regular, library


def get_library_tool_names(library_tools: list[dict[str, Any]]) -> list[str]:
    """Extract tool names from library tool config dicts like ``{"google_search": {}}``."""
    names: list[str] = []
    for t in library_tools:
        if isinstance(t, dict):
            for key in t:
                if key in LIBRARY_TOOL_KEYS and key not in names:
                    names.append(key)
    return names


def _build_mcp_url(base_url: str, api_key: str = "") -> str:
    """Append an API key as a query parameter when provided."""
    if api_key:
        separator = "&" if "?" in base_url else "?"
        return f"{base_url}{separator}apikey={api_key}"
    return base_url


def _build_mcp_connection(
    url: str, api_key: str = "", auth_method: str = "api_key_query",
) -> dict[str, Any]:
    """Build a MultiServerMCPClient connection dict respecting auth_method."""
    conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
    if auth_method == "bearer" and api_key:
        conn["headers"] = {"Authorization": f"Bearer {api_key}"}
    elif auth_method == "api_key_query" and api_key:
        conn["url"] = _build_mcp_url(url, api_key)
    return conn


async def _load_mcp_tool(cfg: dict[str, Any]) -> Any | None:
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
            conn = _build_mcp_connection(url, api_key, auth_method)
            client = MultiServerMCPClient({name: conn})
            return await client.get_tools()

        loaded = await _load_mcp_tools_with_retry(name, _connect)
        logger.info("Loaded %d tools from MCP server '%s'", len(loaded), name)
        return loaded
    except Exception as e:
        logger.error("Failed to load MCP tool '%s': %s", cfg.get("name"), e)
        return None


def _build_per_tool_instructions(
    cfg: dict[str, Any],
    per_tool: dict[str, Any],
) -> str:
    """Build extra instruction text from per-tool config set by the user."""
    source = cfg.get("source_tool", "")
    parts: list[str] = []

    if source == "nango_telegram_toolkit":
        recipients = per_tool.get("recipients", [])
        if recipients:
            entities = ", ".join(recipients)
            parts.append(
                f"[Telegram] Send messages to the following recipients: {entities}."
                " For each recipient, call the 'nango_telegram_send_message' tool"
                " with the recipient value as the 'chat_id' parameter."
                " Telegram messages must be under 4096 characters; summarise if needed."
            )

    elif source == "nango_outlook_toolkit":
        recipients = per_tool.get("recipients", [])
        if recipients:
            emails = ", ".join(recipients)
            parts.append(
                f"[Outlook] Send emails to the following recipients: {emails}."
                " Use the 'nango_outlook_send_message' tool."
                " Format the email body using HTML tags (p, ul/li, h2, br, b)"
                " for proper rendering. Do NOT use markdown syntax."
            )

    elif source == "nango_slack_toolkit":
        channels = per_tool.get("channels", [])
        if channels:
            channel_list = ", ".join(channels)
            parts.append(
                f"[Slack] Prefer sending messages to these channels: {channel_list}. "
                "Use the 'nango_slack_send_message' tool with the appropriate channel ID."
            )

    return "\n".join(parts)


def _namespace_tool_list(tools: list[Any], prefix: str) -> None:
    """Prefix every tool's ``.name`` so tools from different sources
    don't collide (e.g. O365 and Telegram both exposing ``send_message``).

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


def flatten_tools(nested: list[Any]) -> list[Any]:
    """Flatten a list that may contain sub-lists of tools into a single list.

    Also deduplicates by name: if two tools share the same name after
    flattening (shouldn't happen with namespacing, but a safety net),
    the first occurrence wins.  Library config dicts (which have
    no ``.name``) are deduplicated by their dict key instead.
    """
    flat: list[Any] = []
    seen_names: set[str] = set()
    for item in nested:
        items = item if isinstance(item, list) else ([item] if item is not None else [])
        for tool in items:
            if is_library_tool(tool):
                key = next(iter(tool))
                if key in seen_names:
                    logger.warning("Duplicate library tool '%s' dropped", key)
                    continue
                seen_names.add(key)
                flat.append(tool)
                continue

            name = getattr(tool, "name", None)
            if name and name in seen_names:
                logger.warning("Duplicate tool name '%s' dropped", name)
                continue
            if name:
                seen_names.add(name)
            flat.append(tool)
    return flat


# ---------------------------------------------------------------------------
# Per-user OAuth tool loading
# ---------------------------------------------------------------------------

class UserOAuthResult:
    """Result of loading user-specific OAuth tools."""

    __slots__ = ("tools", "missing", "tool_name_to_source")

    def __init__(
        self,
        tools: dict[str, Any],
        missing: list[str],
        tool_name_to_source: dict[str, str] | None = None,
    ) -> None:
        self.tools = tools
        self.tool_name_to_source = tool_name_to_source or {}
        self.missing = missing


_USER_OAUTH_LOADERS: dict[str, Any] = {}


def _register_user_oauth_loaders() -> None:
    if _USER_OAUTH_LOADERS:
        return
    _USER_OAUTH_LOADERS["nango_google_drive_toolkit"] = _load_user_nango_gdrive
    _USER_OAUTH_LOADERS["nango_google_sheets_toolkit"] = _load_user_nango_gsheets
    _USER_OAUTH_LOADERS["nango_google_docs_toolkit"] = _load_user_nango_gdocs
    _USER_OAUTH_LOADERS["nango_google_slides_toolkit"] = _load_user_nango_gslides
    _USER_OAUTH_LOADERS["nango_slack_toolkit"] = _load_user_nango_slack
    _USER_OAUTH_LOADERS["nango_gmail_toolkit"] = _load_user_nango_gmail
    _USER_OAUTH_LOADERS["nango_google_calendar_toolkit"] = _load_user_nango_gcal
    _USER_OAUTH_LOADERS["nango_github_toolkit"] = _load_user_nango_github
    _USER_OAUTH_LOADERS["nango_outlook_toolkit"] = _load_user_nango_outlook
    _USER_OAUTH_LOADERS["nango_linkedin_toolkit"] = _load_user_nango_linkedin
    _USER_OAUTH_LOADERS["nango_asana_toolkit"] = _load_user_nango_asana
    _USER_OAUTH_LOADERS["nango_telegram_toolkit"] = _load_user_nango_telegram
    _USER_OAUTH_LOADERS["nango_salesforce_toolkit"] = _load_user_nango_salesforce
    _USER_OAUTH_LOADERS["nango_instagram_toolkit"] = _load_user_nango_instagram
    _USER_OAUTH_LOADERS["nango_zendesk_toolkit"] = _load_user_nango_zendesk
    _USER_OAUTH_LOADERS["nango_jira_toolkit"] = _load_user_nango_jira
    _USER_OAUTH_LOADERS["nango_facebook_toolkit"] = _load_user_nango_facebook
    _USER_OAUTH_LOADERS["nango_notion_toolkit"] = _load_user_nango_notion
    _USER_OAUTH_LOADERS["nango_mailchimp_toolkit"] = _load_user_nango_mailchimp
    _USER_OAUTH_LOADERS["nango_twitter_toolkit"] = _load_user_nango_twitter
    _USER_OAUTH_LOADERS["nango_confluence_toolkit"] = _load_user_nango_confluence
    _USER_OAUTH_LOADERS["nango_gitlab_toolkit"] = _load_user_nango_gitlab
    _USER_OAUTH_LOADERS["nango_onedrive_toolkit"] = _load_user_nango_onedrive
    _USER_OAUTH_LOADERS["nango_personio_recruiting_toolkit"] = _load_user_nango_personio_recruiting
    _USER_OAUTH_LOADERS["nango_sap_s4hana_toolkit"] = _load_user_nango_sap_s4hana
    _USER_OAUTH_LOADERS["nango_linkedin_org_toolkit"] = _load_user_nango_linkedin_org
    _USER_OAUTH_LOADERS["nango_atlassian_toolkit"] = _load_user_nango_atlassian
    _USER_OAUTH_LOADERS["nango_linear_toolkit"] = _load_user_nango_linear
    _USER_OAUTH_LOADERS["nango_figma_toolkit"] = _load_user_nango_figma
    _USER_OAUTH_LOADERS["nango_paypal_toolkit"] = _load_user_nango_paypal
    _USER_OAUTH_LOADERS["nango_square_toolkit"] = _load_user_nango_square
    _USER_OAUTH_LOADERS["canva_toolkit"] = _load_user_canva


async def load_user_oauth_tools(
    user_id: str,
    oauth_tool_configs: list[dict[str, Any]],
) -> UserOAuthResult:
    """Load OAuth tools using the given user's stored credentials.

    Returns a ``UserOAuthResult`` with:
    * ``tools`` — mapping of LangChain tool name -> tool for replacement
    * ``missing`` — list of ``source_tool`` names the user has not connected
    * ``tool_name_to_source`` — mapping of tool name -> ``source_tool`` so
      callers can rebuild guard configs for dynamically loaded tools
    """
    _register_user_oauth_loaders()

    all_tools: dict[str, Any] = {}
    missing: list[str] = []
    tool_name_to_source: dict[str, str] = {}

    for cfg in oauth_tool_configs:
        source = cfg.get("source_tool", "")
        loader = _USER_OAUTH_LOADERS.get(source)
        if not loader:
            continue
        try:
            loaded = await loader(user_id, cfg)
            if loaded is None:
                missing.append(source)
            elif isinstance(loaded, list):
                for t in loaded:
                    name = getattr(t, "name", None)
                    if name:
                        all_tools[name] = t
                        tool_name_to_source[name] = source
            else:
                name = getattr(loaded, "name", None)
                if name:
                    all_tools[name] = loaded
                    tool_name_to_source[name] = source
        except Exception as exc:
            logger.error(
                "Failed to load user OAuth tool source_tool=%s user=%s: %s",
                source, user_id, exc,
            )
            missing.append(source)

    return UserOAuthResult(
        tools=all_tools,
        missing=missing,
        tool_name_to_source=tool_name_to_source,
    )


async def _load_user_nango_gdrive(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_google_drive_tools import build_nango_google_drive_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_google_drive_toolkit")
    if not row:
        return None
    tools = build_nango_google_drive_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "gdrive")
    logger.info("Loaded %d user Nango Drive tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_gsheets(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_google_sheets_tools import build_nango_google_sheets_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_google_drive_toolkit")
    if not row:
        return None
    tools = build_nango_google_sheets_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "gsheets")
    logger.info("Loaded %d user Nango Sheets tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_gdocs(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_google_docs_tools import build_nango_google_docs_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_google_drive_toolkit")
    if not row:
        return None
    tools = build_nango_google_docs_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "gdocs")
    logger.info("Loaded %d user Nango Docs tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_gslides(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_google_slides_tools import build_nango_google_slides_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_google_drive_toolkit")
    if not row:
        return None
    tools = build_nango_google_slides_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "gslides")
    logger.info("Loaded %d user Nango Slides tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_github(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_github_tools import (
        build_nango_github_mcp_tools,
        build_nango_github_tools,
    )

    row = await nango_connection_dal.get_connection(user_id, "nango_github_toolkit")
    if not row:
        return None
    connection_id = row["connection_id"]

    try:
        tools = await build_nango_github_mcp_tools(connection_id=connection_id)
    except Exception as exc:
        logger.warning(
            "GitHub official MCP failed for user=%s, falling back to proxy: %s",
            user_id, exc,
        )
        tools = build_nango_github_tools(connection_id=connection_id)

    _namespace_tool_list(tools, "github")
    logger.info("Loaded %d user Nango GitHub tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_outlook(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_outlook_tools import build_nango_outlook_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_outlook_toolkit")
    if not row:
        return None
    tools = build_nango_outlook_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "outlook")
    logger.info("Loaded %d user Nango Outlook tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_linkedin(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_linkedin_tools import build_nango_linkedin_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_linkedin_toolkit")
    if not row:
        return None
    tools = build_nango_linkedin_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "linkedin")
    logger.info("Loaded %d user Nango LinkedIn tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_linkedin_org(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_linkedin_org_tools import build_nango_linkedin_org_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_linkedin_org_toolkit")
    if not row:
        return None
    tools = build_nango_linkedin_org_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "linkedin_org")
    logger.info("Loaded %d user Nango LinkedIn Org tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_asana(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_asana_tools import build_nango_asana_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_asana_toolkit")
    if not row:
        return None
    try:
        tools = await build_nango_asana_tools(connection_id=row["connection_id"])
        _namespace_tool_list(tools, "asana")
        logger.info("Loaded %d user Nango Asana tools for user=%s", len(tools), user_id)
        return tools
    except Exception as e:
        logger.error("Failed to load Nango Asana tools for user=%s: %s", user_id, e)
        return None


async def _load_user_nango_telegram(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_telegram_tools import build_nango_telegram_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_telegram_toolkit")
    if not row:
        return None
    tools = build_nango_telegram_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "telegram")
    logger.info("Loaded %d user Nango Telegram tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_salesforce(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_salesforce_tools import build_nango_salesforce_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_salesforce_toolkit")
    if not row:
        return None
    tools = build_nango_salesforce_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "salesforce")
    logger.info("Loaded %d user Nango Salesforce tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_instagram(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_instagram_tools import build_nango_instagram_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_instagram_toolkit")
    if not row:
        return None
    tools = build_nango_instagram_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "instagram")
    logger.info("Loaded %d user Nango Instagram tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_zendesk(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_zendesk_tools import build_nango_zendesk_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_zendesk_toolkit")
    if not row:
        return None
    tools = build_nango_zendesk_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "zendesk")
    logger.info("Loaded %d user Nango Zendesk tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_jira(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_atlassian_tools import build_nango_atlassian_mcp_tools
    from app.features.tools.nango_jira_tools import build_nango_jira_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_atlassian_toolkit")
    if row:
        try:
            tools = await build_nango_atlassian_mcp_tools(connection_id=row["connection_id"])
            _namespace_tool_list(tools, "jira")
            logger.info("Loaded %d user Atlassian MCP tools (jira) for user=%s", len(tools), user_id)
            return tools
        except Exception as exc:
            logger.warning("Atlassian MCP failed for user=%s, falling back to Jira proxy: %s", user_id, exc)

    row = await nango_connection_dal.get_connection(user_id, "nango_jira_toolkit")
    if not row:
        return None
    tools = build_nango_jira_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "jira")
    logger.info("Loaded %d user Nango Jira tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_slack(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_slack_tools import (
        build_nango_slack_mcp_tools,
        build_nango_slack_tools,
    )

    row = await nango_connection_dal.get_connection(user_id, "nango_slack_toolkit")
    if not row:
        return None
    connection_id = row["connection_id"]

    try:
        tools = await build_nango_slack_mcp_tools(connection_id=connection_id)
    except Exception as exc:
        logger.warning(
            "Slack official MCP failed for user=%s, falling back to proxy: %s",
            user_id, exc,
        )
        tools = build_nango_slack_tools(connection_id=connection_id)

    _namespace_tool_list(tools, "slack")
    logger.info("Loaded %d user Nango Slack tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_facebook(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_facebook_tools import build_nango_facebook_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_facebook_toolkit")
    if not row:
        return None
    tools = build_nango_facebook_tools(connection_id=row["connection_id"])
    logger.info("Loaded %d user Nango Facebook tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_twitter(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_twitter_tools import build_nango_twitter_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_twitter_toolkit")
    if not row:
        return None
    tools = build_nango_twitter_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "twitter")
    logger.info("Loaded %d user Nango Twitter tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_gmail(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_gmail_tools import build_nango_gmail_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_gmail_toolkit")
    if not row:
        return None
    tools = build_nango_gmail_tools(connection_id=row["connection_id"])
    logger.info("Loaded %d user Nango Gmail tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_gcal(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_google_calendar_tools import (
        build_nango_google_calendar_tools,
    )

    row = await nango_connection_dal.get_connection(
        user_id, "nango_google_calendar_toolkit",
    )
    if not row:
        return None
    tools = build_nango_google_calendar_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "gcal")
    logger.info(
        "Loaded %d user Nango Calendar tools for user=%s", len(tools), user_id,
    )
    return tools


async def _load_user_nango_notion(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_notion_tools import (
        build_nango_notion_mcp_tools,
        build_nango_notion_tools,
    )

    row = await nango_connection_dal.get_connection(user_id, "nango_notion_toolkit")
    if not row:
        return None
    connection_id = row["connection_id"]

    try:
        tools = await build_nango_notion_mcp_tools(connection_id=connection_id)
    except Exception as exc:
        logger.warning(
            "Notion official MCP failed for user=%s, falling back to proxy: %s",
            user_id, exc,
        )
        tools = build_nango_notion_tools(connection_id=connection_id)

    _namespace_tool_list(tools, "notion")
    logger.info("Loaded %d user Nango Notion tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_mailchimp(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_mailchimp_tools import build_nango_mailchimp_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_mailchimp_toolkit")
    if not row:
        return None
    tools = build_nango_mailchimp_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "mailchimp")
    logger.info("Loaded %d user Nango Mailchimp tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_confluence(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_atlassian_tools import build_nango_atlassian_mcp_tools
    from app.features.tools.nango_confluence_tools import build_nango_confluence_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_atlassian_toolkit")
    if row:
        try:
            tools = await build_nango_atlassian_mcp_tools(connection_id=row["connection_id"])
            _namespace_tool_list(tools, "confluence")
            logger.info("Loaded %d user Atlassian MCP tools (confluence) for user=%s", len(tools), user_id)
            return tools
        except Exception as exc:
            logger.warning("Atlassian MCP failed for user=%s, falling back to Confluence proxy: %s", user_id, exc)

    row = await nango_connection_dal.get_connection(user_id, "nango_confluence_toolkit")
    if not row:
        return None
    tools = build_nango_confluence_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "confluence")
    logger.info("Loaded %d user Nango Confluence tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_whatsapp(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_whatsapp_tools import build_nango_whatsapp_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_whatsapp_toolkit")
    if not row:
        return None
    tools = build_nango_whatsapp_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "whatsapp")
    logger.info("Loaded %d user Nango WhatsApp tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_onedrive(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_onedrive_tools import build_nango_onedrive_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_onedrive_toolkit")
    if not row:
        return None
    tools = build_nango_onedrive_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "onedrive")
    logger.info("Loaded %d user Nango OneDrive tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_personio_recruiting(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_personio_recruiting_tools import build_nango_personio_recruiting_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_personio_recruiting_toolkit")
    if not row:
        return None
    tools = build_nango_personio_recruiting_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "personio_recruiting")
    logger.info("Loaded %d user Nango Personio Recruiting tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_sap_s4hana(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_sap_s4hana_tools import build_nango_sap_s4hana_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_sap_s4hana_toolkit")
    if not row:
        return None
    tools = build_nango_sap_s4hana_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "sap_s4hana")
    logger.info("Loaded %d user Nango SAP S/4HANA tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_gitlab(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_gitlab_tools import build_nango_gitlab_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_gitlab_toolkit")
    if not row:
        return None
    tools = build_nango_gitlab_tools(connection_id=row["connection_id"])
    _namespace_tool_list(tools, "gitlab")
    logger.info("Loaded %d user Nango GitLab tools for user=%s", len(tools), user_id)
    return tools


async def _load_user_nango_atlassian(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_atlassian_tools import build_nango_atlassian_mcp_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_atlassian_toolkit")
    if not row:
        return None
    try:
        tools = await build_nango_atlassian_mcp_tools(connection_id=row["connection_id"])
        _namespace_tool_list(tools, "atlassian")
        logger.info("Loaded %d user Atlassian MCP tools for user=%s", len(tools), user_id)
        return tools
    except Exception as e:
        logger.error("Failed to load Atlassian MCP tools for user=%s: %s", user_id, e)
        return None


async def _load_user_nango_linear(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_linear_tools import build_nango_linear_mcp_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_linear_toolkit")
    if not row:
        return None
    try:
        tools = await build_nango_linear_mcp_tools(connection_id=row["connection_id"])
        _namespace_tool_list(tools, "linear")
        logger.info("Loaded %d user Linear MCP tools for user=%s", len(tools), user_id)
        return tools
    except Exception as e:
        logger.error("Failed to load Linear MCP tools for user=%s: %s", user_id, e)
        return None


async def _load_user_nango_figma(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_figma_tools import build_nango_figma_mcp_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_figma_toolkit")
    if not row:
        return None
    try:
        tools = await build_nango_figma_mcp_tools(connection_id=row["connection_id"])
        _namespace_tool_list(tools, "figma")
        logger.info("Loaded %d user Figma MCP tools for user=%s", len(tools), user_id)
        return tools
    except Exception as e:
        logger.error("Failed to load Figma MCP tools for user=%s: %s", user_id, e)
        return None


async def _load_user_nango_paypal(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_paypal_tools import build_nango_paypal_mcp_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_paypal_toolkit")
    if not row:
        return None
    try:
        tools = await build_nango_paypal_mcp_tools(connection_id=row["connection_id"])
        _namespace_tool_list(tools, "paypal")
        logger.info("Loaded %d user PayPal MCP tools for user=%s", len(tools), user_id)
        return tools
    except Exception as e:
        logger.error("Failed to load PayPal MCP tools for user=%s: %s", user_id, e)
        return None


async def _load_user_nango_square(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    from app.dal import nango_connection_dal
    from app.features.tools.nango_square_tools import build_nango_square_mcp_tools

    row = await nango_connection_dal.get_connection(user_id, "nango_square_toolkit")
    if not row:
        return None
    try:
        tools = await build_nango_square_mcp_tools(connection_id=row["connection_id"])
        _namespace_tool_list(tools, "square")
        logger.info("Loaded %d user Square MCP tools for user=%s", len(tools), user_id)
        return tools
    except Exception as e:
        logger.error("Failed to load Square MCP tools for user=%s: %s", user_id, e)
        return None


async def _load_user_canva(user_id: str, cfg: dict[str, Any]) -> list[Any] | None:
    """Load Canva MCP tools using the OAuth token from the user's Nango connection."""
    from app.dal import nango_connection_dal
    from app.utils.nango_client import NangoProxyClient

    row = await nango_connection_dal.get_connection(user_id, "canva_toolkit")
    if not row:
        return None
    try:
        client = NangoProxyClient("canva", connection_id=row["connection_id"])
        access_token = await client.get_access_token()

        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = REMOTE_MCP_SERVERS["canva"]
        mcp_client = MultiServerMCPClient({
            "canva": {
                "url": url,
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {access_token}"},
            },
        })
        loaded = await mcp_client.get_tools()
        _namespace_tool_list(loaded, "canva")
        logger.info("Loaded %d user Canva tools for user=%s", len(loaded), user_id)
        return loaded
    except Exception as e:
        logger.error("Failed to load Canva tools for user=%s: %s", user_id, e)
        return None
