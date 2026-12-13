"""The test areas of the builder run no tool that needs a reviewer: nobody is asked there.

A guard is a setting of an agent, and a test area has no agent. So there a tool
is guarded when any saved agent or workflow node puts a reviewer in front of it.
"""

from collections.abc import Callable
from typing import Any

import httpx

from app.dal import agent_dal, node_dal, tool_dal
from app.dal.database import db_manager
from app.features.approvals.approval_settings import guarded_skills
from app.graph.nodes.agent_node.tool_execution import build_guard_lookup
from app.utils.logger import get_logger

logger = get_logger(__name__)

_PAGE_SIZE = 1000  # PostgREST gives no more rows at once


def _all_rows(table: str, columns: str) -> list[dict[str, Any]]:
    """Every row. Each page begins after the last id, so a row that is deleted meanwhile hides no other one."""
    rows: list[dict[str, Any]] = []
    while True:
        query = db_manager.table(table).select(columns)
        if rows:
            query = query.gt("id", rows[-1]["id"])
        page = query.order("id").limit(_PAGE_SIZE).execute().data
        if not page:
            return rows
        rows.extend(page)


def _servers(tool: dict[str, Any]) -> set[Any]:
    """Where the tools of this entry come from. Two entries can share it, with another key or name."""
    found: set[Any] = set()
    if tool.get("source_tool"):
        found.add(tool["source_tool"].removesuffix("_toolkit"))
    if tool.get("url"):
        try:
            url = httpx.URL(tool["url"].strip())
            found.add((url.raw_host.rstrip(b"."), url.port, url.path.strip("/")))
        except httpx.InvalidURL:  # nothing can be reached there
            pass
    return found


def _guarded_names(tools: list[dict[str, Any]]) -> set[str]:
    configs = [row["config"] or {} for table in (agent_dal.TABLE, node_dal.TABLE) for row in _all_rows(table, "id,config")]
    guarded = set().union(*map(guarded_skills, configs))
    if not guarded:
        return guarded
    entries = _all_rows(tool_dal.TABLE, "id,source_tool,url")
    inline = [skill for config in configs for skill in config.get("skills") or [] if isinstance(skill, dict)]
    servers = set().union(*(_servers(t) for t in [*entries, *inline] if str(t.get("id")) in guarded))
    guarded |= {str(t["id"]) for t in entries if _servers(t) & servers}
    return guarded | build_guard_lookup({skill: {"enabled": True} for skill in guarded}, {}, tools).keys()


async def why_not_run(tools: list[dict[str, Any]]) -> Callable[[str], str | None]:
    """A function that says why the tool of a name is not run in a test area, or None when it may run.

    ``tools`` is like the ``tool_metadata`` of ``get_tools_and_instructions_for_node``: ``tool_id``, ``source_tool``
    and ``tool_names``, the names that an agent would see. The settings are read here, once for all calls.
    """
    try:
        guarded = _guarded_names(tools)
    except Exception as exc:
        logger.error("Approval settings not read, so this test runs no tool: %s", type(exc).__name__)
        return lambda name: f"The approval settings could not be read, so '{name}' is not run here. Please try again."
    return lambda name: (
        f"'{name}' needs a reviewer, so it is not run here. "
        "Try it in a conversation with its agent, where a reviewer is asked."
    ) if name in guarded else None
