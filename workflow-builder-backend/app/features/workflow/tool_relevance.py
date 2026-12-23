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
    # Search
    (re.compile(r"\b(?:search|look\s*up|find\s+(?:information|data|articles|results))\b", re.I),
     ["searxng_search", "crawl4ai"]),
    (re.compile(r"\b(?:web\s?pages?|web\s?sites?|links?|urls?|articles?)\b", re.I),
     ["crawl4ai"]),
    (re.compile(r"\b(?:maps?|locations?|directions|routes?|places?|nearby|opening\s+hours|weather|geocod\w*)\b", re.I),
     ["google_maps_toolkit"]),
    (re.compile(r"\b(?:stocks?|share\s+prices?|tickers?|dividends?|financial\s+statements?|balance\s+sheets?|income\s+statements?|"
                r"cash\s+flows?|market\s+cap\w*|yahoo\s+finance|μετοχ\w+|μ[εέ]ρ[ιί]σμα\w*|χρηματιστ[ηή]ρι\w+|ισολογισμ\w+|"
                r"οικονομικ\w+\s+καταστ[αά]σε\w+)\b", re.I),
     ["yahoo_finance_toolkit"]),

    # Documents -- Word
    (re.compile(r"\b(?:word|docx|document\s+creat|create\s+(?:a\s+)?document|report\s+creat|write\s+(?:a\s+)?report|letters?|proposals?|"
                r"(?:meeting\s+)minutes|minutes\s+of|έγγραφ\w+|αναφορ[άέ]\w*|εκθέσ\w+|έκθεσ\w+|επιστολ\w+|προσφορ[άέ]\w*|πρακτικ[άώ]\w*)\b", re.I),
     ["word_toolkit"]),
    (re.compile(r"\b(?:template|placeholder|fill\s+in)\b", re.I),
     ["word_toolkit"]),

    # Documents -- Excel
    (re.compile(r"\b(?:excel|xlsx|spreadsheets?|workbooks?|budgets?|(?:υπο)?λογιστικ\w+\s+φύλλ\w+|προϋπολογισμ\w+)\b", re.I),
     ["excel_toolkit"]),

    # Documents -- PowerPoint
    (re.compile(r"\b(?:powerpoint|pptx|presentations?|slides?|decks?|παρουσ[ιί][αά]σ\w+|διαφάνει\w+)\b", re.I),
     ["powerpoint_toolkit"]),

    # Documents -- PDF
    (re.compile(r"\b(?:pdfs?|convert\s+to\s+pdf|brochures?|flyers?|leaflets?|certificates?|φυλλάδι\w*|μπροσούρ\w+|πιστοποιητικ\w+)\b", re.I),
     ["pdf_toolkit"]),

    # Documents -- general file ops
    (re.compile(r"\b(?:download\s+(?:link|file)|file\s+download)\b", re.I),
     ["file_download_toolkit"]),
    (re.compile(r"\b(?:markitdown|read\s+(?:document|file))\b", re.I),
     ["markitdown_toolkit"]),

    # Design / diagrams
    (re.compile(r"\b(?:diagram|flowchart|draw\.?io)\b", re.I),
     ["drawio_toolkit"]),

    # Dev / code
    (re.compile(r"\b(?:code\s+exec|run\s+(?:python|code|script)|execute\s+code)\b", re.I),
     ["sandbox_toolkit"]),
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
Example: ["excel_toolkit", "word_toolkit"]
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
        logger.warning("LLM tool relevance scorer failed: %s", type(exc).__name__)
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
