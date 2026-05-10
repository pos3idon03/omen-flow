"""Build a lightweight tool catalogue for the Agent Planner.

The catalogue provides tool names, descriptions, and categories so the
planner LLM can recommend appropriate tools without connecting to MCP servers.
"""

from __future__ import annotations


from app.dal import tool_dal

CatalogueEntry = dict[str, str]

_CATEGORY_PATTERNS: dict[str, list[str]] = {
    "search": [
        "google_search", "tavily_search", "searxng_search",
        "searxng_academic_search", "searxng_news_search",
        "searxng_image_search", "searxng_discussion_search",
        "firecrawl_toolkit", "url_context",
    ],
    "communication": [
        "nango_slack_toolkit", "nango_gmail_toolkit", "nango_outlook_toolkit",
        "nango_telegram_toolkit", "nango_whatsapp_toolkit",
        "nango_mailchimp_toolkit",
    ],
    "social_media": [
        "nango_linkedin_toolkit", "nango_linkedin_org_toolkit",
        "nango_twitter_toolkit", "nango_instagram_toolkit",
        "nango_facebook_toolkit",
    ],
    "productivity": [
        "nango_google_calendar_toolkit", "nango_asana_toolkit",
        "nango_jira_toolkit", "nango_notion_toolkit",
        "nango_confluence_toolkit", "todoist_toolkit",
    ],
    "file_management": [
        "nango_google_drive_toolkit", "nango_google_sheets_toolkit",
        "nango_google_docs_toolkit", "nango_google_slides_toolkit",
        "nango_onedrive_toolkit",
        "excel_toolkit", "word_toolkit", "powerpoint_toolkit", "pdf_toolkit",
        "markitdown_toolkit", "file_download_toolkit",
    ],
    "browser_automation": [
        "playwright_toolkit", "skyvern_toolkit",
    ],
    "development": [
        "nango_github_toolkit", "nango_gitlab_toolkit", "code_execution",
        "sandbox_toolkit",
    ],
    "crm_erp": [
        "nango_salesforce_toolkit", "nango_zendesk_toolkit",
        "nango_personio_recruiting_toolkit", "nango_sap_s4hana_toolkit",
    ],
    "design": [
        "drawio_toolkit", "mermaid_chart_toolkit", "canva_toolkit",
        "slidespeak_toolkit", "alai_toolkit",
    ],
    "finance": [
        "alphavantage", "mydata_toolkit", "stripe_toolkit",
    ],
    "maps": [
        "google_maps",
    ],
    "weather": [
        "openweathermap",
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
