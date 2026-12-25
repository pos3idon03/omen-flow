"""Build a lightweight tool catalogue for the Agent Planner.

The catalogue provides tool names, descriptions, and categories so the
planner LLM can recommend appropriate tools without connecting to MCP servers.
Of a connected app it also says which actions an admin has chosen, and which of them ask first.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any, NotRequired, TypedDict

from app.dal import connected_apps_dal, tool_dal
from app.features.tools.connected_apps import added
from app.features.tools.connected_apps.catalogue import ALWAYS, READS, WRITES, Kind, app_of, is_connected_app
from app.utils.logger import get_logger

logger = get_logger(__name__)


class CatalogueEntry(TypedDict):
    name: str
    description: str
    source_tool: str
    category: str
    actions: NotRequired[dict[Kind, list[str]]]  # the labels of a connected app's actions. Not there when nobody knows them
    can_run_freely: NotRequired[bool]  # whether a builder can let a change of this app run without an approval, also one not chosen here


CONNECTED_APPS = "connected_apps"  # the category
_MAX_LABEL = 60  # characters. An app that an admin has added brings its own labels, for at most 30 actions
_HOW_TO_USE_APPS = """\
- Use a connected app only for the actions that are listed with it. When what is asked for is not among them, say so \
honestly and promise it nowhere.
- What reads runs freely. What asks first waits for the yes of a person each time, by itself. In a schedule nobody is in the \
chat: there it is refused, unless the Approvals Page or Slack is chosen for the app in its Guard Config.
- It works with the account of whoever the run acts for. So each person connects their own first, in the chat app under \
Settings > Connected accounts. A schedule uses the account of whoever last saved the schedule. A shared bot has no \
account, so it cannot use the app."""
_FOR_AN_AGENT = """\
- Name what an app cannot do here in failure_points and negative_constraints. The prompt of the agent speaks only of the \
listed actions, and lets the agent say honestly when it is asked for another one."""

_CATEGORY_PATTERNS: dict[str, list[str]] = {
    "search": [
        "searxng_search", "searxng_academic_search", "searxng_news_search",
        "searxng_image_search", "searxng_discussion_search",
        "crawl4ai", "google_maps_toolkit",
    ],
    "file_management": [
        "excel_toolkit", "word_toolkit", "powerpoint_toolkit", "pdf_toolkit",
        "markitdown_toolkit", "file_download_toolkit",
    ],
    "development": [
        "sandbox_toolkit",
    ],
    "design": [
        "drawio_toolkit",
    ],
    "finance": [
        "yahoo_finance_toolkit",
    ],
}

_SOURCE_TO_CATEGORY: dict[str, str] = {}
for _cat, _sources in _CATEGORY_PATTERNS.items():
    for _src in _sources:
        _SOURCE_TO_CATEGORY[_src] = _cat


def _categorize_tool(source_tool: str) -> str:
    """Return a human-readable category for a tool based on its source_tool key."""
    if not source_tool:
        return "custom"
    return _SOURCE_TO_CATEGORY.get(source_tool, "custom")


def filter_catalogue_by_names(
    catalogue: list[CatalogueEntry],
    names: set[str],
) -> list[CatalogueEntry]:
    """Keep catalogue rows whose name is in *names* (stable order: catalogue order)."""
    if not names:
        return []
    return [t for t in catalogue if t.get("name") in names]


def app_name(said: str, catalogue: list[CatalogueEntry]) -> str:
    """The name of the tool that *said* names, by its name or its source: the prompt shows both.

    *said* itself when it names none, or a source that several tools have.
    """
    key = said.strip().lower()
    for field in ("name", "source_tool"):
        found = {t["name"] for t in catalogue if key and (t[field] or "").strip().lower() == key}
        if found:
            return found.pop() if len(found) == 1 else said
    return said


def with_app_names(analysis: dict[str, Any], catalogue: list[CatalogueEntry]) -> dict[str, Any]:
    """*analysis* with the app's names for the recommended tools, each once. What is no tool stays as it is."""
    recommended = analysis.get("recommended_tools")
    if not isinstance(recommended, list):
        return analysis
    tools: list[Any] = []
    names: set[str] = set()
    for tool in recommended:
        if isinstance(tool, dict) and isinstance(tool.get("name"), str):
            name = app_name(tool["name"], catalogue)
            if name in names:
                continue
            names.add(name)
            tool = {**tool, "name": name}
        tools.append(tool)
    return {**analysis, "recommended_tools": tools}


def entry_of(row: dict[str, Any], saved: dict[str, Any] | None = None) -> CatalogueEntry:
    """What a planner may know about a tool. No secrets or URLs. ``saved`` are the stored actions of an app that an admin added."""
    is_app = is_connected_app(row.get("id"))
    entry: CatalogueEntry = {
        "name": row.get("name", ""),
        "description": row.get("description", ""),
        "source_tool": row.get("source_tool", ""),
        "category": CONNECTED_APPS if is_app else _categorize_tool(row.get("source_tool", "")),
    }
    if is_app:
        app = app_of(str(row["id"])) or added.shown(row, saved)
        entry["can_run_freely"] = any(action.kind == WRITES for action in app.actions)
        if chosen := [action for action in app.actions if action.slug in row["composio_actions"]]:  # none, when they could not be read
            entry["actions"] = {kind: [a.label for a in chosen if a.kind == kind] for kind in (READS, WRITES, ALWAYS)}
    return entry


async def build_tool_catalogue() -> list[CatalogueEntry]:
    """All tools as they are now, simplified (see ``entry_of``): an app that was just added is in the next planning."""
    rows = await tool_dal.list_tools()
    saved: dict[str, dict[str, Any]] = {}
    if any(is_connected_app(row["id"]) and not app_of(str(row["id"])) for row in rows):
        try:
            saved = await connected_apps_dal.listed_apps()
        except Exception as exc:  # then a planner knows these apps by their names only
            logger.warning("The actions of the added apps were not read: %s", type(exc).__name__)
    return [entry_of(row, saved.get(str(row["id"]))) for row in rows]


def asks_first(entry: CatalogueEntry) -> bool:
    """Whether this is a connected app that can change something here, or of which nobody knows that it cannot."""
    actions = entry.get("actions")
    return entry["category"] == CONNECTED_APPS and (not actions or bool(actions[WRITES] or actions[ALWAYS]))


def free_when_off(app: CatalogueEntry) -> bool:
    """Whether some of its changes run without an approval when a builder turns that off. The others ask in the chat then.

    Not when its actions cannot be read: only those of an added app cannot, and they always ask.
    """
    actions = app.get("actions")
    return bool(actions and actions[WRITES])


def actions_for_prompt(app: CatalogueEntry) -> str:
    """What a planner reads of a connected app, and not its description, which speaks of all that the app could do."""
    if not (actions := app.get("actions")):
        return "what it may do cannot be read now, so promise no action of it"
    parts = (("reads", actions[READS]), ("asks a person first", [*actions[WRITES], *actions[ALWAYS]]))
    return "; ".join(f"{what}: {', '.join(map(_quoted_label, labels))}" for what, labels in parts if labels)


def _quoted_label(label: str) -> str:
    """The words of somebody else, which cannot leave their line."""
    return json.dumps(" ".join(label.split())[:_MAX_LABEL], ensure_ascii=False)


def how_to_use_apps(catalogue: Sequence[CatalogueEntry]) -> str:
    """The rules for a planner. Empty without a connected app."""
    return _HOW_TO_USE_APPS if any(tool["category"] == CONNECTED_APPS for tool in catalogue) else ""


def format_catalogue_for_prompt(catalogue: list[CatalogueEntry]) -> str:
    """Format the tool catalogue as a concise text block for LLM prompts."""
    if not catalogue:
        return "(No tools available)"

    categories: dict[str, list[CatalogueEntry]] = {}
    for tool in catalogue:
        cat = tool["category"]
        categories.setdefault(cat, []).append(tool)

    lines: list[str] = []
    for cat, tools in sorted(categories.items()):
        lines.append(f"\n### {cat.replace('_', ' ').title()}")
        for t in tools:
            if cat == CONNECTED_APPS:
                lines.append(f"- **{' '.join(t['name'].split())}**: {actions_for_prompt(t)}")
                continue
            desc = t["description"][:120] if t["description"] else "No description"
            lines.append(f"- **{t['name']}** ({t['source_tool']}): {desc}")
    if rules := how_to_use_apps(catalogue):
        lines.append(f"\n### How to use connected apps\n{rules}\n{_FOR_AN_AGENT}")

    return "\n".join(lines)
