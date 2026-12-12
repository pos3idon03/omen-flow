"""Tool management: loading MCP and native tools at runtime."""

from typing import Any

from app.dal import tool_dal
from app.features.tools.loaders import files, mcp, native, sandbox, searxng
from app.models.enums import ToolType
from app.utils.logger import get_logger

logger = get_logger(__name__)

BUILTIN_LOADERS: dict[str, Any] = {}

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


def _register_builtin_loaders() -> None:
    """Lazily populate the registry so imports happen only once."""
    if BUILTIN_LOADERS:
        return
    BUILTIN_LOADERS["drawio_toolkit"] = mcp.load_drawio_toolkit
    BUILTIN_LOADERS["excel_toolkit"] = mcp.load_excel_toolkit
    BUILTIN_LOADERS["markitdown_toolkit"] = mcp.load_markitdown_toolkit
    BUILTIN_LOADERS["word_toolkit"] = mcp.load_word_toolkit
    BUILTIN_LOADERS["powerpoint_toolkit"] = mcp.load_powerpoint_toolkit
    BUILTIN_LOADERS["pdf_toolkit"] = mcp.load_pdf_toolkit
    BUILTIN_LOADERS["google_search"] = native.load_google_search
    BUILTIN_LOADERS["google_maps"] = native.load_google_maps
    BUILTIN_LOADERS["url_context"] = native.load_url_context
    BUILTIN_LOADERS["code_execution"] = native.load_code_execution
    BUILTIN_LOADERS["sandbox_toolkit"] = sandbox.load_sandbox_toolkit
    BUILTIN_LOADERS["file_download_toolkit"] = files.load_file_download_toolkit
    BUILTIN_LOADERS["searxng_search"] = searxng.load_searxng_search
    BUILTIN_LOADERS["searxng_academic_search"] = searxng.load_searxng_academic_search
    BUILTIN_LOADERS["searxng_news_search"] = searxng.load_searxng_news_search
    BUILTIN_LOADERS["searxng_image_search"] = searxng.load_searxng_image_search
    BUILTIN_LOADERS["searxng_discussion_search"] = searxng.load_searxng_discussion_search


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
    workflow_id: str = "",
    node_name: str = "",
) -> tuple[list[Any], list[str], list[dict[str, str]], dict[str, str], list[str]]:
    """Load tools and collect their instruction texts.

    *tool_configs* (``tool_id -> per-tool config``) is accepted for call-site
    compatibility; none of the remaining tools take per-tool instructions.

    *workflow_id* and *node_name* only label the warning logged when a
    referenced tool no longer exists.

    Returns ``(raw_tools, instructions, tool_metadata, tool_name_to_skill_id,
    failed_sources)`` where *tool_metadata* is a list of dicts with keys
    ``name``, ``description``, ``instructions``, and ``tool_id``;
    *tool_name_to_skill_id* maps each loaded LangChain tool name back to the
    parent skill UUID.
    """
    configs = await _resolve_tool_refs(
        tool_refs, workflow_id=workflow_id, node_name=node_name,
    )
    tools: list[Any] = []
    instructions: list[str] = []
    tool_metadata: list[dict[str, str]] = []
    tool_name_to_skill_id: dict[str, str] = {}
    failed_sources: list[str] = []

    for cfg in configs:
        skill_id = str(cfg.get("id", ""))
        source = cfg.get("source_tool", "")
        is_oauth_placeholder = source in OAUTH_SOURCE_TOOLS
        tool = await _load_tool_from_config(cfg)
        if tool:
            tools.append(tool)
            _record_tool_name_mapping(tool, skill_id, tool_name_to_skill_id)
        elif not is_oauth_placeholder and source:
            failed_sources.append(source)

        instr = cfg.get("instructions", "").strip()
        if instr:
            instructions.append(instr)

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
            "instructions": instr,
            "reference": reference_text,
            "source_tool": cfg.get("source_tool", ""),
        })

    if failed_sources:
        logger.warning(
            "Tool loading completed with %d failed source(s): %s",
            len(failed_sources), ", ".join(failed_sources),
        )

    return tools, instructions, tool_metadata, tool_name_to_skill_id, failed_sources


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
    *,
    workflow_id: str = "",
    node_name: str = "",
) -> list[dict[str, Any]]:
    """Convert a mixed list of IDs / dicts into full config dicts.

    An ID with no matching tool (deleted since the workflow was saved) is
    skipped with a warning naming the workflow, node and tool ID.
    """
    ids_to_fetch: list[str] = []
    direct_configs: list[dict[str, Any]] = []

    for ref in refs:
        if isinstance(ref, str):
            ids_to_fetch.append(ref)
        elif isinstance(ref, dict):
            direct_configs.append(ref)

    fetched = await tool_dal.get_tools_by_ids(ids_to_fetch)

    found = {str(cfg.get("id", "")) for cfg in fetched}
    for tool_id in dict.fromkeys(ids_to_fetch):
        if tool_id not in found:
            logger.warning(
                "Workflow '%s' node '%s': tool %s no longer exists, running without it",
                workflow_id, node_name, tool_id,
            )

    return fetched + direct_configs


async def _load_tool_from_config(cfg: dict[str, Any]) -> Any | None:
    source = cfg.get("source_tool", "")
    tool_type = cfg.get("tool_type", ToolType.MCP)
    if tool_type in (ToolType.LANGCHAIN, "langchain", ToolType.LIBRARY, "library"):
        return await _load_builtin_tool(cfg)
    _register_builtin_loaders()
    if source and source in BUILTIN_LOADERS:
        return await _load_builtin_tool(cfg)
    return await mcp.load_mcp_tool(cfg)


async def _load_builtin_tool(cfg: dict[str, Any]) -> Any | None:
    _register_builtin_loaders()
    source = cfg.get("source_tool", "")
    loader = BUILTIN_LOADERS.get(source)
    if not loader:
        logger.warning("No builtin loader for source_tool='%s'", source)
        return None
    return await loader(cfg)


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


# Every per-user loader fetched tokens through Nango and is gone; the OAuth
# routes and this registry are removed with the rest of the OAuth flow.
_USER_OAUTH_LOADERS: dict[str, Any] = {}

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
