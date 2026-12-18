"""The test areas of the builder run no tool that needs a reviewer: nobody is asked there.

A guard is a setting of an agent, and a test area has no agent. So there a tool
is guarded when any saved agent or workflow node puts a reviewer in front of it.
The extra tools of a plan's step follow the same rule (``guarded_anywhere``).
"""

import uuid
from collections.abc import Callable
from typing import Any

import httpx

from app.dal import agent_dal, node_dal, tool_dal
from app.dal.database import db_manager
from app.features.approvals.approval_settings import guarded_skills
from app.features.tools.package_of_command import packages_of
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.graph.nodes.agent_node.tool_execution import build_guard_lookup
from app.utils.logger import get_logger

logger = get_logger(__name__)

_ANY_PACKAGE = ("a command", None)  # of a command line whose package cannot be told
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
    command, args = tool.get("command"), tool.get("args")
    if command and isinstance(command, str) and isinstance(args, list):
        packages = packages_of(command, [str(arg) for arg in args])
        found |= {_ANY_PACKAGE} if packages is None else {("a command", (command, name)) for name in packages}
    return found


def _may_be_one_server(one: set[Any], other: set[Any]) -> bool:
    """A command line whose package cannot be told may start what any other command line starts."""
    if one & other:
        return True
    return _ANY_PACKAGE in one | other and all(any(place[0] == "a command" for place in s) for s in (one, other))


def _guarded(entries: list[dict[str, Any]] | None = None) -> set[str]:
    """What anybody put a reviewer in front of: ids of tools, also of others at the same server, and names.

    ``entries`` are all saved tools, when the caller has read them.
    """
    configs = [row["config"] or {} for table in (agent_dal.TABLE, node_dal.TABLE) for row in _all_rows(table, "id,config")]
    guarded = set().union(*map(guarded_skills, configs))
    if not guarded:
        return guarded
    if entries is None:
        entries = _all_rows(tool_dal.TABLE, "id,source_tool,url,command,args")
    inline = [skill for config in configs for skill in config.get("skills") or [] if isinstance(skill, dict)]
    servers = [_servers(t) for t in [*entries, *inline] if str(t.get("id")) in guarded]
    return guarded | {str(t["id"]) for t in entries if any(_may_be_one_server(_servers(t), guard) for guard in servers)}


def _is_uuid(text: str) -> bool:
    try:
        uuid.UUID(text)
    except ValueError:
        return False
    return True


def _may_provide(entry: dict[str, Any], name: str) -> bool:
    """Whether this saved tool may be where the agent's tool ``name`` comes from. The names of a custom server are not known here."""
    source = entry.get("source_tool") or ""
    if source not in BUILTIN_BY_SOURCE:
        return True
    if source == "crawl4ai" and name == "read_web_pages":
        return True
    if source == "file_download_toolkit" and name.startswith("get_") and name.endswith("_download_link"):
        return True
    return name == source or f"{name}_".startswith(f"{source.removesuffix('_toolkit')}_")


def guarded_anywhere(entries: list[dict[str, Any]]) -> set[str]:
    """The ids of those saved tools that need a reviewer on any agent or workflow node. ``entries`` are all of them.

    A deep agent's settings can hold the name of a tool instead of an id. When that may be one of an entry's
    tools, the entry counts. What is raised here means that nobody knows, so nothing may be taken as free.
    """
    guarded = _guarded(entries)
    ids = {str(entry["id"]) for entry in entries}
    names = {one for one in guarded - ids if not _is_uuid(one)}  # the others are ids of deleted tools
    return {
        str(entry["id"]) for entry in entries
        if str(entry["id"]) in guarded or any(_may_provide(entry, name) for name in names)
    }


def _guarded_names(tools: list[dict[str, Any]]) -> set[str]:
    guarded = _guarded()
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
