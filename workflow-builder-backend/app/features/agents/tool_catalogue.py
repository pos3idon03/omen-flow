"""Build a lightweight tool catalogue for the Agent Planner.

The catalogue provides tool names, descriptions, and categories so the
planner LLM can recommend appropriate tools without connecting to MCP servers.
"""

from __future__ import annotations


from app.dal import tool_dal

CatalogueEntry = dict[str, str]

_CATEGORY_PATTERNS: dict[str, list[str]] = {
    "search": [
        "google_search", "searxng_search",
        "searxng_academic_search", "searxng_news_search",
        "searxng_image_search", "searxng_discussion_search",
        "url_context",
    ],
    "file_management": [
        "excel_toolkit", "word_toolkit", "powerpoint_toolkit", "pdf_toolkit",
        "markitdown_toolkit", "file_download_toolkit",
    ],
    "development": [
        "code_execution", "sandbox_toolkit",
    ],
    "design": [
        "drawio_toolkit",
    ],
    "maps": [
        "google_maps",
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


async def build_tool_catalogue() -> list[dict[str, str]]:
    """Fetch all tools from the DB and return a simplified catalogue.

    Each entry contains only the fields relevant for planner context:
    name, description, source_tool, and category. No secrets or URLs.
    """
    rows = await tool_dal.list_tools()
    catalogue: list[dict[str, str]] = []
    for row in rows:
        catalogue.append({
            "name": row.get("name", ""),
            "description": row.get("description", ""),
            "source_tool": row.get("source_tool", ""),
            "category": _categorize_tool(row.get("source_tool", "")),
        })
    return catalogue


def format_catalogue_for_prompt(catalogue: list[dict[str, str]]) -> str:
    """Format the tool catalogue as a concise text block for LLM prompts."""
    if not catalogue:
        return "(No tools available)"

    categories: dict[str, list[dict[str, str]]] = {}
    for tool in catalogue:
        cat = tool["category"]
        categories.setdefault(cat, []).append(tool)

    lines: list[str] = []
    for cat, tools in sorted(categories.items()):
        lines.append(f"\n### {cat.replace('_', ' ').title()}")
        for t in tools:
            desc = t["description"][:120] if t["description"] else "No description"
            lines.append(f"- **{t['name']}** ({t['source_tool']}): {desc}")

    return "\n".join(lines)
