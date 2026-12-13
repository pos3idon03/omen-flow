"""Citation extraction and correctness scoring for RAG answers.

When answers are generated with inline ``[N: description]`` citations,
this module extracts them and scores:
- citation_precision: fraction of citations that are valid (supported
  by the cited chunk).
- citation_recall: fraction of answer claims that are backed by a
  citation.
"""

import json
import re
import time
from typing import Any

from litellm import acompletion

from app.features.rag.embedding_manager import resolve_model_connection
from app.features.settings.settings_manager import get_system_llm_model_string
from app.utils.logger import get_logger

logger = get_logger(__name__)

_CITATION_PATTERN = re.compile(r"\[(\d+)(?::\s*[^\]]+)?\]")

_PRECISION_PROMPT = (
    "You are a citation verification judge. For each cited passage, "
    "determine if the claim referencing it is actually supported by the "
    "passage content.\n\n"
    "Return a JSON array of objects:\n"
    '  {"ref": N, "supported": true/false}\n\n'
    "Return ONLY valid JSON."
)

_RECALL_PROMPT = (
    "You are a claim extraction judge. Identify every factual claim in "
    "the answer. For each claim, determine if it has an inline citation "
    "(e.g. [1: filename, p.3] or [1]) directly supporting it.\n\n"
    "Return a JSON object:\n"
    '  {"total_claims": N, "cited_claims": M}\n\n'
    "Return ONLY valid JSON."
)


def extract_citations(answer_text: str) -> list[int]:
    """Extract numeric citation indices from ``[N: ...]`` markers."""
    return sorted(set(int(m) for m in _CITATION_PATTERN.findall(answer_text)))


async def score_citation_correctness(
    answer: str,
    chunks: list[dict[str, Any]],
    *,
    citation_map: dict[int, dict[str, Any]] | None = None,
    llm_model: str,
    connection_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Score citation precision and recall for an answer.

    When *citation_map* is provided (from ``_build_eval_context``), it
    maps 1-based citation indices to chunk metadata.  Otherwise falls
    back to positional mapping.

    Returns dict with ``citation_precision``, ``citation_recall``,
    and ``cited_chunk_ids``.
    """
    cited_indices = extract_citations(answer)
    if not cited_indices:
        return {
            "citation_precision": 0.0,
            "citation_recall": 0.0,
            "cited_chunk_ids": [],
        }

    t_start = time.monotonic()

    cmap = citation_map or _build_positional_map(chunks)

    passage_map: dict[int, str] = {}
    cited_ids: list[str] = []
    for idx in cited_indices:
        entry = cmap.get(idx, {})
        passage_map[idx] = entry.get("chunk_text", "")[:500]
        chunk_id = entry.get("id", "")
        if chunk_id:
            cited_ids.append(chunk_id)

    precision = await _score_precision(
        answer, cited_indices, passage_map, llm_model, connection_kwargs,
    )
    recall = await _score_recall(answer, llm_model, connection_kwargs)

    elapsed = time.monotonic() - t_start
    logger.info(
        "citation_correctness: %d citations, precision=%.2f, recall=%.2f in %.2fs",
        len(cited_indices), precision, recall, elapsed,
    )

    return {
        "citation_precision": precision,
        "citation_recall": recall,
        "cited_chunk_ids": cited_ids,
    }


def _build_positional_map(
    chunks: list[dict[str, Any]],
) -> dict[int, dict[str, Any]]:
    """Build a 1-based index map from a flat chunk list (legacy fallback)."""
    return {
        i: {
            "id": str(c.get("id", "")),
            "chunk_text": c.get("chunk_text", "")[:500],
        }
        for i, c in enumerate(chunks, 1)
    }


async def _acompletion_with_fallback(
    model: str,
    messages: list[dict[str, Any]],
    *,
    connection_kwargs: dict[str, Any] | None = None,
    **kwargs: Any,
) -> Any:
    """Call ``acompletion`` with automatic fallback to system primary LLM.

    ``api_base`` is explicitly included in every call (defaulting to
    ``None``) so that litellm's shared httpx client does not leak a
    cached base URL from a previous provider (e.g. Ollama → Vertex AI).
    """
    call_kwargs = dict(connection_kwargs or {})
    call_kwargs.setdefault("api_base", None)
    try:
        return await acompletion(
            model=model,
            messages=messages,
            **call_kwargs,
            **kwargs,
        )
    except Exception as primary_err:
        logger.warning(
            "Citation LLM call failed with model %s: %s — falling back to system primary",
            model, type(primary_err).__name__,
        )
        try:
            fallback_model = await get_system_llm_model_string("primary")
            if fallback_model and fallback_model != model:
                fallback_conn = dict(await resolve_model_connection(fallback_model))
                fallback_conn.setdefault("api_base", None)
                return await acompletion(
                    model=fallback_model,
                    messages=messages,
                    **fallback_conn,
                    **kwargs,
                )
        except Exception as fallback_err:
            logger.error("Fallback LLM call also failed: %s", type(fallback_err).__name__)
        raise primary_err


async def _score_precision(
    answer: str,
    cited_indices: list[int],
    passage_map: dict[int, str],
    llm_model: str,
    connection_kwargs: dict[str, Any] | None = None,
) -> float:
    """Fraction of cited passages that actually support the claims."""
    passages_text = "\n\n".join(
        f"[{idx}] {passage_map.get(idx, '(passage not found)')}"
        for idx in cited_indices
    )
    user_msg = (
        f"Answer:\n{answer}\n\n"
        f"Cited passages:\n{passages_text}"
    )
    try:
        response = await _acompletion_with_fallback(
            llm_model,
            [
                {"role": "system", "content": _PRECISION_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            connection_kwargs=connection_kwargs,
            temperature=0.0,
        )
        raw = response.choices[0].message.content.strip()
        json_match = re.search(r"\[.*\]", raw, re.DOTALL)
        if not json_match:
            return 0.0
        items = json.loads(json_match.group())
        if not items:
            return 0.0
        supported = sum(1 for i in items if i.get("supported"))
        return supported / len(items)
    except Exception as e:
        logger.warning("Citation precision scoring failed: %s", type(e).__name__)
        return 0.0


async def _score_recall(
    answer: str,
    llm_model: str,
    connection_kwargs: dict[str, Any] | None = None,
) -> float:
    """Fraction of claims in the answer that are backed by a citation."""
    try:
        response = await _acompletion_with_fallback(
            llm_model,
            [
                {"role": "system", "content": _RECALL_PROMPT},
                {"role": "user", "content": f"Answer:\n{answer}"},
            ],
            connection_kwargs=connection_kwargs,
            temperature=0.0,
        )
        raw = response.choices[0].message.content.strip()
        json_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not json_match:
            return 0.0
        data = json.loads(json_match.group())
        total = data.get("total_claims", 0)
        cited = data.get("cited_claims", 0)
        if total == 0:
            return 0.0
        return min(1.0, cited / total)
    except Exception as e:
        logger.warning("Citation recall scoring failed: %s", type(e).__name__)
        return 0.0
