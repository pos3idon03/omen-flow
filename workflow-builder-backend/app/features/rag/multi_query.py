"""Multi-query retrieval: generate diverse query reformulations via LLM.

Given a single user query the LLM produces N alternative phrasings that
capture different angles, synonyms, or sub-questions.  Running each
variation through the retrieval pipeline and merging results improves
recall for ambiguous or multi-faceted queries.
"""

import time
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.features.rag.embedding_manager import resolve_model_connection
from app.features.workflow.llm_provider import init_chat_llm
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import counted_as

logger = get_logger(__name__)

_SYSTEM_PROMPT = (
    "You are a search query optimizer. Given a user question, generate "
    "{count} alternative search queries that approach the topic from "
    "different angles. Each query should use different keywords or "
    "phrasing to maximize the chance of finding relevant documents.\n\n"
    "Rules:\n"
    "- Output ONLY the queries, one per line\n"
    "- Do NOT number them or add prefixes\n"
    "- Do NOT repeat the original query verbatim\n"
    "- Keep each query concise (under 30 words)\n"
    "- Vary vocabulary, specificity, and perspective"
)


@counted_as("knowledge_search")
async def generate_query_variations(
    query: str,
    *,
    count: int = 3,
    llm_model: str,
    temperature: float = 0.7,
) -> list[str]:
    """Return up to *count* alternative query formulations.

    The original query is always prepended to the result list so callers
    can iterate over all variations uniformly.
    """
    t_start = time.monotonic()
    logger.info(
        "generate_query_variations: query_len=%d count=%d model=%s",
        len(query), count, llm_model,
    )

    try:
        conn = await resolve_model_connection(llm_model)
        llm = init_chat_llm({
            "model": llm_model,
            "temperature": temperature,
            **conn,
        })
        messages = [
            SystemMessage(content=_SYSTEM_PROMPT.format(count=count)),
            HumanMessage(content=query),
        ]
        response = await llm.ainvoke(messages)
        raw = extract_text_content(response.content)
        variations = _parse_variations(raw, count)
    except Exception as e:
        logger.error("Multi-query generation failed: %s", type(e).__name__)
        variations = []

    result = [query] + variations
    elapsed = time.monotonic() - t_start
    logger.info(
        "generate_query_variations: produced %d variations (+ original) in %.2fs",
        len(variations), elapsed,
    )
    return result


def _parse_variations(raw: str, max_count: int) -> list[str]:
    """Extract clean query lines from LLM output."""
    lines: list[str] = []
    for line in raw.strip().splitlines():
        cleaned = line.strip().lstrip("0123456789.-) ").strip()
        if cleaned and len(cleaned) > 5:
            lines.append(cleaned)
        if len(lines) >= max_count:
            break
    return lines
