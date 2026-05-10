"""Rule-based tool relevance scoring.

Given an SOP text and available tool metadata, determines which toolkit
``source_tool`` values are most likely needed.  This avoids dumping all
toolkit instruction manuals into the system prompt -- only the predicted
relevant ones are injected as pre-flight context.

The scorer uses keyword/phrase matching against the SOP.  It is
intentionally rule-based (no LLM call) so it adds zero latency.
"""

from __future__ import annotations

import re
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Keyword → source_tool mapping
#
# Each key is a regex pattern matched against the SOP text (case-insensitive).
# Values are the ``source_tool`` identifiers that should be surfaced when
# that pattern matches.
# ---------------------------------------------------------------------------

_KEYWORD_TO_SOURCES: list[tuple[re.Pattern[str], list[str]]] = [
    # Search & web
    (re.compile(r"\b(?:search|look\s*up|find\s+(?:information|data|articles|results))\b", re.I),
     ["tavily_search", "searxng_search", "google_search"]),
    (re.compile(r"\b(?:scrape|crawl|extract\s+(?:from\s+)?(?:web|url|page|site))\b", re.I),
     ["firecrawl_toolkit"]),
    (re.compile(r"\b(?:browse|navigate|open\s+(?:url|page|website))\b", re.I),
     ["playwright_toolkit", "browser_use_toolkit", "skyvern_toolkit"]),
    (re.compile(r"\burl\s+context\b", re.I),
     ["url_context"]),

    # Documents -- Word
    (re.compile(r"\b(?:word|docx|document\s+creat|create\s+(?:a\s+)?document|report\s+creat|write\s+(?:a\s+)?report)\b", re.I),
     ["word_toolkit"]),
    (re.compile(r"\b(?:template|placeholder|fill\s+in)\b", re.I),
     ["word_toolkit"]),

    # Documents -- Excel
    (re.compile(r"\b(?:excel|xlsx|spreadsheet|workbook)\b", re.I),
     ["excel_toolkit"]),

    # Documents -- PowerPoint
    (re.compile(r"\b(?:powerpoint|pptx|presentation|slide(?:s)?)\b", re.I),
     ["powerpoint_toolkit"]),

    # Documents -- PDF
    (re.compile(r"\b(?:pdf|convert\s+to\s+pdf)\b", re.I),
     ["pdf_toolkit"]),

    # Documents -- general file ops
    (re.compile(r"\b(?:download\s+(?:link|file)|file\s+download)\b", re.I),
     ["file_download_toolkit"]),
    (re.compile(r"\b(?:markitdown|read\s+(?:document|file))\b", re.I),
     ["markitdown_toolkit"]),

    # Communication
    (re.compile(r"\b(?:email|gmail|send\s+(?:an?\s+)?(?:email|message\s+(?:to|via)\s+(?:email|gmail)))\b", re.I),
     ["nango_gmail_toolkit"]),
    (re.compile(r"\b(?:outlook|send\s+(?:via\s+)?outlook)\b", re.I),
     ["nango_outlook_toolkit"]),
    (re.compile(r"\b(?:slack|send\s+(?:to\s+)?slack|post\s+(?:to\s+)?slack)\b", re.I),
     ["nango_slack_toolkit"]),
    (re.compile(r"\b(?:telegram|send\s+(?:to\s+)?telegram)\b", re.I),
     ["nango_telegram_toolkit"]),
    (re.compile(r"\b(?:whatsapp)\b", re.I),
     ["nango_whatsapp_toolkit"]),

    # Social media
    (re.compile(r"\b(?:linkedin|post\s+(?:to\s+)?linkedin)\b", re.I),
     ["nango_linkedin_toolkit", "nango_linkedin_org_toolkit"]),
    (re.compile(r"\b(?:twitter|tweet|post\s+(?:to\s+)?twitter)\b", re.I),
     ["nango_twitter_toolkit"]),
    (re.compile(r"\b(?:instagram)\b", re.I),
     ["nango_instagram_toolkit"]),
    (re.compile(r"\b(?:facebook)\b", re.I),
     ["nango_facebook_toolkit"]),

    # Productivity / project management
    (re.compile(r"\b(?:jira|ticket|issue\s+track)\b", re.I),
     ["nango_jira_toolkit"]),
    (re.compile(r"\b(?:asana)\b", re.I),
     ["nango_asana_toolkit"]),
    (re.compile(r"\b(?:linear)\b", re.I),
     ["nango_linear_toolkit"]),
    (re.compile(r"\b(?:notion)\b", re.I),
     ["nango_notion_toolkit"]),
    (re.compile(r"\b(?:confluence|wiki)\b", re.I),
     ["nango_confluence_toolkit"]),
    (re.compile(r"\b(?:todoist|to.?do)\b", re.I),
     ["todoist_toolkit"]),
    (re.compile(r"\b(?:calendar|schedule|event|meeting)\b", re.I),
     ["nango_google_calendar_toolkit"]),

    # Google workspace
    (re.compile(r"\b(?:google\s+drive|gdrive)\b", re.I),
     ["nango_google_drive_toolkit"]),
    (re.compile(r"\b(?:google\s+sheets?|gsheet)\b", re.I),
     ["nango_google_sheets_toolkit"]),
    (re.compile(r"\b(?:google\s+docs?|gdoc)\b", re.I),
     ["nango_google_docs_toolkit"]),
    (re.compile(r"\b(?:google\s+slides?)\b", re.I),
     ["nango_google_slides_toolkit"]),

    # OneDrive / Microsoft
    (re.compile(r"\b(?:onedrive|sharepoint)\b", re.I),
     ["nango_onedrive_toolkit"]),

    # Design / diagrams
    (re.compile(r"\b(?:diagram|flowchart|draw\.?io)\b", re.I),
     ["drawio_toolkit"]),
    (re.compile(r"\b(?:mermaid|chart|graph\s+diagram)\b", re.I),
     ["mermaid_chart_toolkit"]),
    (re.compile(r"\b(?:canva|design\s+(?:a\s+)?(?:post|banner|image))\b", re.I),
     ["canva_toolkit"]),

    # Dev / code
    (re.compile(r"\b(?:github|git\s+repo|pull\s+request|PR)\b", re.I),
     ["nango_github_toolkit"]),
    (re.compile(r"\b(?:gitlab)\b", re.I),
     ["nango_gitlab_toolkit"]),
    (re.compile(r"\b(?:code\s+exec|run\s+(?:python|code|script)|execute\s+code)\b", re.I),
     ["code_execution"]),

    # CRM / ERP
    (re.compile(r"\b(?:salesforce|crm)\b", re.I),
     ["nango_salesforce_toolkit"]),
    (re.compile(r"\b(?:zendesk|support\s+ticket)\b", re.I),
     ["nango_zendesk_toolkit"]),
    (re.compile(r"\b(?:sap|s4hana)\b", re.I),
     ["nango_sap_s4hana_toolkit"]),
    (re.compile(r"\b(?:personio|recruit|hiring)\b", re.I),
     ["nango_personio_recruiting_toolkit"]),

    # Finance
    (re.compile(r"\b(?:stock|finance|market\s+data|alpha\s*vantage)\b", re.I),
     ["alphavantage"]),
    (re.compile(r"\b(?:yahoo\s+finance)\b", re.I),
     ["yahoo_finance_toolkit"]),
    (re.compile(r"\b(?:stripe|payment|invoice)\b", re.I),
     ["stripe_toolkit"]),
    (re.compile(r"\b(?:mydata|aade|tax)\b", re.I),
     ["mydata_toolkit"]),

    # Maps / weather
    (re.compile(r"\b(?:map|location|directions|places?|geocod)\b", re.I),
     ["google_maps"]),
    (re.compile(r"\b(?:weather|forecast|temperature)\b", re.I),
     ["openweathermap"]),

    # Meta / ads
    (re.compile(r"\b(?:meta\s+ads?|facebook\s+ads?|ad\s+campaign)\b", re.I),
     ["meta_ads_toolkit"]),

    # Figma
    (re.compile(r"\b(?:figma)\b", re.I),
     ["nango_figma_toolkit"]),
]


def score_tool_relevance(
    sop_text: str,
    tool_metadata: list[dict[str, Any]],
) -> set[str]:
    """Return the ``source_tool`` names predicted to be relevant.

    Matches SOP keywords against available toolkit sources.  Only sources
    that actually exist in *tool_metadata* are returned so the caller
    never gets a source that has no loaded instructions.
    """
    if not sop_text or not tool_metadata:
        return set()

    available_sources = {
        m.get("source_tool", "").strip()
        for m in tool_metadata
        if m.get("source_tool", "").strip()
    }

    matched: set[str] = set()
    for pattern, sources in _KEYWORD_TO_SOURCES:
        if pattern.search(sop_text):
            for src in sources:
                if src in available_sources:
                    matched.add(src)

    if matched:
        logger.info(
            "Tool relevance scorer matched %d source(s) from SOP: %s",
            len(matched), ", ".join(sorted(matched)),
        )

    return matched


# ---------------------------------------------------------------------------
# LLM-based tool relevance scorer (fallback for ambiguous intents)
# ---------------------------------------------------------------------------

_LLM_TOOL_SELECTION_PROMPT = """\
You are a tool selection expert. Given a task description and a list of \
available toolkits, identify which toolkits are MOST LIKELY needed to \
complete the task.

Available toolkits:
{toolkit_catalogue}

Task description:
{task_text}

Respond with ONLY a JSON array of toolkit source names that are relevant. \
Example: ["excel_toolkit", "nango_gmail_toolkit"]
If none are relevant, respond with: []
"""

_MIN_TOOLKITS_FOR_LLM = 3
_MAX_KEYWORD_MATCHES_FOR_LLM_FALLBACK = 1


async def score_tool_relevance_llm(
    task_text: str,
    tool_metadata: list[dict[str, Any]],
    llm: Any,
) -> set[str]:
    """LLM-based tool relevance when keyword matching is insufficient.

    Only called as a fallback when the keyword scorer returns few results
    and there are multiple toolkits available.  Returns ``source_tool``
    names predicted to be relevant.
    """
    import json
    from langchain_core.messages import HumanMessage

    if not task_text or not tool_metadata or not llm:
        return set()

    source_to_summary: dict[str, str] = {}
    for meta in tool_metadata:
        src = meta.get("source_tool", "").strip()
        if not src or src in source_to_summary:
            continue
        summary = (meta.get("summary") or meta.get("description") or "").strip()
        if summary:
            source_to_summary[src] = summary

    if len(source_to_summary) < _MIN_TOOLKITS_FOR_LLM:
        return set()

    catalogue_lines = [
        f"- {src}: {desc}" for src, desc in sorted(source_to_summary.items())
    ]
    catalogue_text = "\n".join(catalogue_lines)

    prompt = _LLM_TOOL_SELECTION_PROMPT.format(
        toolkit_catalogue=catalogue_text,
        task_text=task_text[:2000],
    )

    try:
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        content = (
            response.content
            if isinstance(response.content, str)
            else str(response.content)
        ).strip()

        content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()

        selected = json.loads(content)
        if not isinstance(selected, list):
            return set()

        valid = {s for s in selected if s in source_to_summary}
        if valid:
            logger.info(
                "LLM tool relevance scorer selected %d source(s): %s",
                len(valid), ", ".join(sorted(valid)),
            )
        return valid

    except (json.JSONDecodeError, Exception) as exc:
        logger.warning("LLM tool relevance scorer failed: %s", exc)
        return set()


async def score_tool_relevance_with_fallback(
    sop_text: str,
    user_message: str,
    tool_metadata: list[dict[str, Any]],
    llm: Any | None = None,
) -> set[str]:
    """Combined scorer: keyword-first with LLM fallback for ambiguous cases.

    Uses the fast keyword scorer first.  When it returns few matches and
    an LLM is available, falls back to LLM-based selection using the
    user message (which may contain more semantic context than the SOP).
    """
    keyword_matches = score_tool_relevance(sop_text, tool_metadata)

    if len(keyword_matches) > _MAX_KEYWORD_MATCHES_FOR_LLM_FALLBACK:
        return keyword_matches

    if not llm:
        return keyword_matches

    available_sources = {
        m.get("source_tool", "").strip()
        for m in tool_metadata
        if m.get("source_tool", "").strip()
    }
    if len(available_sources) < _MIN_TOOLKITS_FOR_LLM:
        return keyword_matches

    combined_text = f"{sop_text}\n\nUser request: {user_message}" if user_message else sop_text
    llm_matches = await score_tool_relevance_llm(combined_text, tool_metadata, llm)

    return keyword_matches | llm_matches
