"""LLM-based reranking for RAG retrieval results.

After initial retrieval and fusion, the reranker scores each candidate
chunk against the original user query using an LLM.  Chunks are scored
in batches to minimise API calls, then sorted by relevance score.
"""

import json
import re
import time
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.features.rag.embedding_manager import resolve_model_connection
from app.features.workflow.llm_provider import init_chat_llm
from app.models.rag import MAX_CHUNK_CHARS
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import counted_as

logger = get_logger(__name__)

_BATCH_SIZE = 10

_SYSTEM_PROMPT = (
    "You are a relevance scoring engine. Given a user query and a list of "
    "text passages, score each passage on how relevant it is to answering "
    "the query.\n\n"
    "Output a JSON array of objects with two keys:\n"
    '  - "index": the passage number (0-based)\n'
    '  - "score": relevance score from 0 to 10 (10 = perfectly relevant)\n\n'
    "Rules:\n"
    "- Score ONLY based on how useful the passage is for answering the query\n"
    "- 0 means completely irrelevant, 10 means directly and fully answers the query\n"
    "- Output ONLY valid JSON, no explanation"
)


async def rerank(
    query: str,
    candidates: list[dict[str, Any]],
    *,
    top_k: int = 5,
    llm_model: str,
    temperature: float = 0.0,
    text_key: str = "chunk_text",
) -> list[dict[str, Any]]:
    """Score and reorder *candidates* by LLM-judged relevance to *query*.

    Parameters
    ----------
    query:
        The original user question.
    candidates:
        Retrieval results, each containing at least a text field.
    top_k:
        Number of results to return after reranking.
    llm_model:
        LiteLLM model string for the reranker.
    text_key:
        Key in each candidate dict that holds the passage text.

    Returns
    -------
    Reranked list (best first), each augmented with ``rerank_score``.
    """
    if not candidates:
        return []

    t_start = time.monotonic()
    logger.info(
        "rerank: query_len=%d candidates=%d top_k=%d model=%s",
        len(query), len(candidates), top_k, llm_model,
    )

    scored: list[dict[str, Any]] = []
    for batch_start in range(0, len(candidates), _BATCH_SIZE):
        batch = candidates[batch_start : batch_start + _BATCH_SIZE]
        batch_scores = await _score_batch(query, batch, llm_model, temperature, text_key)
        for idx, item in enumerate(batch):
            enriched = dict(item)
            enriched["rerank_score"] = batch_scores.get(idx, 0.0)
            scored.append(enriched)

    scored.sort(key=lambda d: d.get("rerank_score", 0.0), reverse=True)
    result = scored[:top_k]

    elapsed = time.monotonic() - t_start
    logger.info(
        "rerank complete: %d -> %d results in %.2fs",
        len(candidates), len(result), elapsed,
    )
    return result


@counted_as("knowledge_search")
async def _score_batch(
    query: str,
    batch: list[dict[str, Any]],
    llm_model: str,
    temperature: float,
    text_key: str,
) -> dict[int, float]:
    """Ask the LLM to score a batch of passages against the query."""
    passages_text = _format_passages(batch, text_key)
    user_msg = f"Query: {query}\n\nPassages:\n{passages_text}"

    try:
        conn = await resolve_model_connection(llm_model)
        llm = init_chat_llm({"model": llm_model, "temperature": temperature, **conn})
        response = await llm.ainvoke([
            SystemMessage(content=_SYSTEM_PROMPT),
            HumanMessage(content=user_msg),
        ])
        raw = extract_text_content(response.content)
        return _parse_scores(raw, len(batch))
    except Exception as e:
        logger.error("Reranker batch scoring failed: %s", type(e).__name__)
        return {}


def _format_passages(
    batch: list[dict[str, Any]],
    text_key: str,
) -> str:
    """Build a numbered passage list for the LLM prompt."""
    lines: list[str] = []
    for idx, item in enumerate(batch):
        text = str(item.get(text_key, item.get("source", "")))[:MAX_CHUNK_CHARS]
        lines.append(f"[{idx}] {text}")
    return "\n\n".join(lines)


def _parse_scores(raw: str, batch_size: int) -> dict[int, float]:
    """Extract index->score mapping from LLM JSON output."""
    json_match = re.search(r"\[.*\]", raw, re.DOTALL)
    if not json_match:
        logger.warning("Reranker: no JSON array found in response")
        return {}

    try:
        items = json.loads(json_match.group())
    except json.JSONDecodeError as e:
        logger.warning("Reranker: JSON parse error: %s", type(e).__name__)
        return {}

    scores: dict[int, float] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        idx = item.get("index")
        score = item.get("score", 0)
        if isinstance(idx, int) and 0 <= idx < batch_size:
            try:
                scores[idx] = float(score)
            except (TypeError, ValueError):
                scores[idx] = 0.0
    return scores
