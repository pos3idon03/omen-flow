"""Seed built-in tools on application startup."""

import json
import uuid
from pathlib import Path
from typing import Any

from app.dal import tool_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)

_INSTRUCTIONS_DIR = Path(__file__).parent / "instructions"


def _load_builtin_tools() -> list[dict[str, Any]]:
    """Load built-in tool definitions from JSON files in the instructions folder."""
    tools: list[dict[str, Any]] = []
    for path in sorted(_INSTRUCTIONS_DIR.glob("*.json")):
        with path.open(encoding="utf-8") as f:
            tool = json.load(f)
        for key in ("instructions", "reference", "recipes"):
            if isinstance(tool.get(key), list):
                tool[key] = "\n".join(tool[key])
        tools.append(tool)
    return sorted(tools, key=lambda t: t["source_tool"])


BUILTIN_TOOLS: list[dict[str, Any]] = _load_builtin_tools()

BUILTIN_BY_SOURCE: dict[str, dict[str, Any]] = {
    t["source_tool"]: t for t in BUILTIN_TOOLS if t.get("source_tool")
}


async def seed_builtin_tools() -> None:
    """Ensure all built-in tools exist in the database (idempotent)."""
    await _cleanup_removed_builtins()
    for tool_def in BUILTIN_TOOLS:
        await _seed_single_tool(tool_def)


_REMOVED_BUILTIN_SOURCES = frozenset({
    "fabric_toolkit",
    "github_toolkit",
    "o365_toolkit",
    "linkedin_toolkit",
    "google_drive_toolkit",
    "alai_toolkit",
    "alphavantage",
    "browser_use_toolkit",
    "canva_toolkit",
    "firecrawl_toolkit",
    "mermaid_chart_toolkit",
    "meta_ads_toolkit",
    "mydata_toolkit",
    "nango_asana_toolkit",
    "nango_atlassian_toolkit",
    "nango_confluence_toolkit",
    "nango_facebook_toolkit",
    "nango_figma_toolkit",
    "nango_github_toolkit",
    "nango_gitlab_toolkit",
    "nango_gmail_toolkit",
    "nango_google_calendar_toolkit",
    "nango_google_docs_toolkit",
    "nango_google_drive_toolkit",
    "nango_google_sheets_toolkit",
    "nango_google_slides_toolkit",
    "nango_instagram_toolkit",
    "nango_jira_toolkit",
    "nango_linear_toolkit",
    "nango_linkedin_org_toolkit",
    "nango_linkedin_toolkit",
    "nango_mailchimp_toolkit",
    "nango_notion_toolkit",
    "nango_onedrive_toolkit",
    "nango_outlook_toolkit",
    "nango_paypal_toolkit",
    "nango_personio_recruiting_toolkit",
    "nango_salesforce_toolkit",
    "nango_sap_s4hana_toolkit",
    "nango_slack_toolkit",
    "nango_square_toolkit",
    "nango_telegram_toolkit",
    "nango_twitter_toolkit",
    "nango_whatsapp_toolkit",
    "nango_zendesk_toolkit",
    "openweathermap",
    "playwright_toolkit",
    "semgrep_toolkit",
    "skyvern_toolkit",
    "slidespeak_toolkit",
    "stripe_toolkit",
    "tavily_search",
    "todoist_toolkit",
    "yahoo_finance_toolkit",
})


async def _cleanup_removed_builtins() -> None:
    """Delete database rows for built-in tools whose instruction files have been removed."""
    for source in _REMOVED_BUILTIN_SOURCES:
        try:
            existing = await tool_dal.find_by_source_tool(source)
            if existing:
                await tool_dal.delete_tool(existing["id"])
                logger.info("Removed stale built-in tool '%s'", source)
        except Exception as exc:
            logger.warning("Failed to clean up removed built-in '%s': %s", source, exc)


_NON_DB_KEYS = frozenset({"summary", "reference", "recipes"})


async def _seed_single_tool(tool_def: dict[str, Any]) -> None:
    source = tool_def["source_tool"]
    existing = await tool_dal.find_by_source_tool(source)
    if existing:
        logger.debug("Built-in tool '%s' already exists, skipping seed", source)
        return

    data = {
        "id": str(uuid.uuid4()),
        "api_key": "",
        "url": "",
        **{k: v for k, v in tool_def.items() if k not in _NON_DB_KEYS},
    }
    await tool_dal.create_tool(data)
    logger.info("Seeded built-in tool '%s'", tool_def["name"])
