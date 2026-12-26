"""Tool management: loading the tools of an agent at runtime."""

import asyncio
from time import monotonic
from typing import Any

from app.dal import tool_dal
from app.features.tools import kept_tools
from app.features.tools.connection import ONLY_OF_SAVED_TOOLS, signs_in_per_person
from app.features.tools.loaders import composio, crawl4ai, files, google_maps, mcp, sandbox, searxng
from app.features.tracing.tracing_projects import step_span
from app.models.enums import AuthMethod
from app.utils.errors import ToolNotConfiguredError
from app.utils.logger import get_logger

logger = get_logger(__name__)

BUILTIN_LOADERS: dict[str, Any] = {}

# Agents that were only told that a tool is missing gave opening hours from memory as if they had looked them up.
TELL_WITHOUT = (
    "Begin your answer by saying that this tool is not available and why. Never present what you know from memory "
    "as if it was looked up: leave out details that change, such as opening hours."
)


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
    BUILTIN_LOADERS["yahoo_finance_toolkit"] = mcp.load_yahoo_finance_toolkit
    BUILTIN_LOADERS["sandbox_toolkit"] = sandbox.load_sandbox_toolkit
    BUILTIN_LOADERS["file_download_toolkit"] = files.load_file_download_toolkit
    BUILTIN_LOADERS["searxng_search"] = searxng.load_searxng_search
    BUILTIN_LOADERS["searxng_academic_search"] = searxng.load_searxng_academic_search
    BUILTIN_LOADERS["searxng_news_search"] = searxng.load_searxng_news_search
    BUILTIN_LOADERS["searxng_image_search"] = searxng.load_searxng_image_search
    BUILTIN_LOADERS["searxng_discussion_search"] = searxng.load_searxng_discussion_search
    BUILTIN_LOADERS["crawl4ai"] = crawl4ai.load_crawl4ai
    BUILTIN_LOADERS[google_maps.SOURCE] = google_maps.load_google_maps_toolkit


async def get_tools_and_instructions_for_node(
    tool_refs: list[Any],
    *,
    workflow_id: str = "",
    node_name: str = "",
    user_id: str,
    reuse: dict[str, Any] | None = None,
) -> tuple[list[Any], list[str], list[dict[str, Any]], dict[str, str], list[str]]:
    """Load tools and collect their instruction texts, for ``user_id``: an OAuth tool uses that person's account.

    *reuse* keeps what was loaded of the other tools, by tool id: whoever loads again for another person passes it back.
    ``kept_tools`` keeps most of them for everybody.

    *tool_refs* are ids of tools, or whole config dicts (legacy path).
    *workflow_id* and *node_name* only label the warning logged when a
    referenced tool no longer exists.

    Returns ``(raw_tools, instructions, tool_metadata, tool_name_to_skill_id,
    failed_sources)`` where *tool_metadata* is a list of dicts with keys
    ``name``, ``description``, ``instructions``, ``tool_id`` and ``tool_names``,
    the names this skill provides; *tool_name_to_skill_id* maps each loaded
    LangChain tool name back to the parent skill UUID. When several skills
    provide a name it is the first one, whose tool ``flatten_tools`` keeps.
    A tool that lacks what somebody has to enter first is in *tool_metadata*
    with the reason in ``not_configured``. ``per_user`` marks a tool that signs in with the account of each person.
    One that names neither a source nor an address or a command can never be loaded: ``has_no_loader``. Those of a connected
    app say in ``asks_first``, ``always_asks`` and ``only_reads`` which of their names need an approval.
    """
    from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE

    configs = await _resolve_tool_refs(
        tool_refs, workflow_id=workflow_id, node_name=node_name,
    )
    tools: list[Any] = []
    instructions: list[str] = []
    tool_metadata: list[dict[str, Any]] = []
    tool_name_to_skill_id: dict[str, str] = {}
    failed_sources: list[str] = []

    # Together, as each can take seconds. What one raises comes back as its result, so that all have ended after this.
    results = await asyncio.gather(*(_loaded(cfg, user_id, reuse) for cfg in configs), return_exceptions=True)
    for cfg, result in zip(configs, results, strict=True):
        skill_id = str(cfg.get("id", ""))
        source = cfg.get("source_tool") or ""  # NULL for a server that somebody added by its address
        per_user = {"per_user": True} if signs_in_per_person(cfg) else {}
        if isinstance(result, ToolNotConfiguredError):
            # No failure that passes by itself: the agent works without the tool, and can tell people why.
            logger.warning("Workflow '%s' node '%s' runs without %s: %s", workflow_id, node_name, source, result)
            tool_metadata.append({
                "tool_id": skill_id, "name": cfg.get("name", ""), "summary": f"Not available. {result} {TELL_WITHOUT}", "description": "",
                "instructions": "", "reference": "", "source_tool": source, "tool_names": [],
                "not_configured": str(result), **per_user,
            })
            continue
        if isinstance(result, BaseException):
            raise result
        tool = result
        tool_names = _names_of(tool) if tool else []
        if tool:
            tools.append(tool)
            for name in tool_names:
                tool_name_to_skill_id.setdefault(name, skill_id)
        elif source:
            failed_sources.append(source)

        builtin = BUILTIN_BY_SOURCE.get(source, {})
        shipped = builtin.get("instructions", "").strip()
        instr = cfg.get("instructions")
        instr = shipped if instr is None else instr.strip()  # emptied by somebody is not the same as never given
        if instr:
            instructions.append(instr)

        # The reference is a shorter form of the shipped instructions, so an edited text goes before it.
        reference_text = cfg.get("reference") or (builtin.get("reference", "") if instr == shipped else "")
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
            "source_tool": source,
            "tool_names": tool_names,
            "has_no_loader": not source and not tool and not mcp.has_server(cfg),
            **per_user,
            **(composio.approval_marks(tool) if cfg.get("auth_method") == AuthMethod.COMPOSIO else {}),
        })

    if failed_sources:
        logger.warning(
            "Tool loading completed with %d failed source(s): %s",
            len(failed_sources), ", ".join(failed_sources),
        )

    return tools, instructions, tool_metadata, tool_name_to_skill_id, failed_sources


async def _loaded(cfg: dict[str, Any], user_id: str, reuse: dict[str, Any] | None) -> Any | None:
    """One toolkit, from memory when it is there. The one place that knows how long that took and where it came from."""
    began, skill_id = monotonic(), str(cfg.get("id") or "")
    shared = bool(skill_id) and not signs_in_per_person(cfg)
    if shared and reuse is not None and skill_id in reuse:
        return reuse[skill_id]
    if not user_id and signs_in_per_person(cfg):
        return await _load_tool_from_config(cfg, user_id="")  # an agent is built before anybody is known: no step of its own
    from_memory, not_configured = False, None
    with step_span("load-toolkit", **{"tool.name": str(cfg.get("source_tool") or cfg.get("name") or skill_id)}) as facts:
        tool = None
        try:
            if kept_tools.may_be_kept(cfg):
                tool, from_memory = await kept_tools.get(cfg, lambda: _load_tool_from_config(cfg, user_id=""))
            else:
                tool = await _load_tool_from_config(cfg, user_id=user_id)
        except ToolNotConfiguredError as exc:
            not_configured = exc
        facts |= {
            "toolkit.from_memory": from_memory, "toolkit.tools": len(_names_of(tool)) if tool else 0,
            "toolkit.not_configured": not_configured is not None,
        }
        # Most loaders log what went wrong and give nothing. An app that this person has not connected is no fault.
        if not tool and not (not_configured and signs_in_per_person(cfg)):
            facts["error.type"] = type(not_configured).__name__ if not_configured else "NothingLoaded"
    if not_configured:
        raise not_configured
    if shared and reuse is not None:
        reuse[skill_id] = tool
    logger.info(
        "Toolkit %s: %.1f s, from_memory=%s", cfg.get("source_tool") or skill_id, monotonic() - began, from_memory,
    )
    return tool


async def load_ahead(tool_refs: list[Any]) -> None:
    """Load those of these tools that can be kept, so that the first message does not wait for them."""
    configs = [cfg for cfg in await _resolve_tool_refs(tool_refs) if kept_tools.may_be_kept(cfg)]
    with step_span("load-tools-ahead"):
        results = await asyncio.gather(*(_loaded(cfg, "", None) for cfg in configs), return_exceptions=True)
    for cfg, result in zip(configs, results, strict=True):
        if isinstance(result, Exception):
            logger.warning("Tool %s was not loaded ahead: %s", cfg["id"], type(result).__name__)


def _names_of(tool: Any) -> list[str]:
    """The names of what a skill was loaded as: a tool, or a list of tools."""
    if isinstance(tool, list):
        return [name for t in tool for name in _names_of(t)]
    name = getattr(tool, "name", "")
    return [name] if name else []


async def _resolve_tool_refs(
    refs: list[Any],
    *,
    workflow_id: str = "",
    node_name: str = "",
) -> list[dict[str, Any]]:
    """Convert a mixed list of IDs / dicts into full config dicts.

    An ID with no matching tool (deleted since the workflow was saved) and a
    built-in tool that the app no longer has are skipped with a warning naming
    the workflow, node and tool.
    """
    ids_to_fetch: list[str] = []
    direct_configs: list[dict[str, Any]] = []

    for ref in refs:
        if isinstance(ref, str):
            ids_to_fetch.append(ref)
        elif isinstance(ref, dict):
            broken = {k: "" for k in ("url", "source_tool") if not isinstance(ref.get(k) or "", str)}
            # Who edits a workflow may not have a command run by it, and it is no place for secrets.
            known = {k: v for k, v in ref.items() if k not in ONLY_OF_SAVED_TOOLS}
            direct_configs.append({**known, **broken})

    fetched = [kept_tools.SavedTool(row) for row in await tool_dal.get_tools_by_ids(ids_to_fetch)]

    found = {str(cfg.get("id", "")) for cfg in fetched}
    gone = [tool_id for tool_id in dict.fromkeys(ids_to_fetch) if tool_id not in found]
    configs: list[dict[str, Any]] = []
    for cfg in fetched + direct_configs:
        if _is_gone(cfg):
            gone.append(cfg["source_tool"])
        else:
            configs.append(cfg)
    for tool in gone:
        logger.warning(
            "Workflow '%s' node '%s': tool %s no longer exists, running without it",
            workflow_id, node_name, tool,
        )
    return configs


def _is_gone(cfg: dict[str, Any]) -> bool:
    """Whether this is a built-in tool that the app no longer has. An MCP server that somebody added has an address or a command."""
    _register_builtin_loaders()
    source = cfg.get("source_tool")
    return bool(source) and source not in BUILTIN_LOADERS and not mcp.has_server(cfg)


async def _load_tool_from_config(cfg: dict[str, Any], *, user_id: str) -> Any | None:
    """The source decides, not the type in the row, which can be an old one. ``user_id``: whom a custom tool acts for."""
    _register_builtin_loaders()
    if loader := BUILTIN_LOADERS.get(cfg.get("source_tool")):
        return await loader(cfg)
    if cfg.get("auth_method") == AuthMethod.COMPOSIO:
        return await composio.load_connected_app(cfg, user_id=user_id)
    return await mcp.load_mcp_tool(cfg, user_id=user_id)


def flatten_tools(nested: list[Any]) -> list[Any]:
    """Flatten a list that may contain sub-lists of tools into a single list.

    Also deduplicates by name: if two tools share the same name after
    flattening (shouldn't happen with namespacing, but a safety net),
    the first occurrence wins.
    """
    flat: list[Any] = []
    seen_names: set[str] = set()
    for item in nested:
        items = item if isinstance(item, list) else ([item] if item is not None else [])
        for tool in items:
            name = getattr(tool, "name", None)
            if name and name in seen_names:
                logger.warning("Duplicate tool name '%s' dropped", name)
                continue
            if name:
                seen_names.add(name)
            flat.append(tool)
    return flat
