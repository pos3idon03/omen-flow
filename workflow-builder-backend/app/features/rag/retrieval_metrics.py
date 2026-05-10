"""Pure retrieval-quality metrics for RAG evaluation.

All functions are deterministic and make no LLM/network calls.
They compare a ranked list of retrieved document IDs against a set of
known-relevant IDs.
"""

import math
from typing import Any


def recall_at_k(
    retrieved_ids: list[str],
    relevant_ids: set[str],
    k: int,
) -> float:
    """Fraction of relevant documents found in the top-k retrieved results."""
    if not relevant_ids:
        return 0.0
    top_k = retrieved_ids[:k]
    found = sum(1 for rid in top_k if rid in relevant_ids)
    return found / len(relevant_ids)


def mrr(retrieved_ids: list[str], relevant_ids: set[str]) -> float:
    """Mean Reciprocal Rank: 1/rank of the first relevant document."""
    for rank, rid in enumerate(retrieved_ids, start=1):
        if rid in relevant_ids:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(
    retrieved_ids: list[str],
    relevant_ids: set[str],
    k: int,
) -> float:
    """Normalized Discounted Cumulative Gain at k.

    Uses binary relevance (1 if relevant, 0 otherwise).
    """
    top_k = retrieved_ids[:k]
    dcg = sum(
        (1.0 / math.log2(rank + 1)) if rid in relevant_ids else 0.0
        for rank, rid in enumerate(top_k, start=1)
    )
    ideal_hits = min(len(relevant_ids), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    if idcg == 0.0:
        return 0.0
    return dcg / idcg


def compute_retrieval_metrics(
    retrieved_ids: list[str],
    relevant_ids: list[str] | set[str],
    k: int = 5,
) -> dict[str, float]:
    """Compute all retrieval metrics and return them as a dict."""
    rel_set = set(relevant_ids) if not isinstance(relevant_ids, set) else relevant_ids
    return {
        "recall_at_k": round(recall_at_k(retrieved_ids, rel_set, k), 4),
        "mrr": round(mrr(retrieved_ids, rel_set), 4),
        "ndcg_at_k": round(ndcg_at_k(retrieved_ids, rel_set, k), 4),
    }


def extract_chunk_ids(results: list[dict[str, Any]]) -> list[str]:
    """Extract ordered chunk IDs from retrieval results."""
    ids: list[str] = []
    for item in results:
        chunk_id = item.get("id")
        if chunk_id is not None:
            ids.append(str(chunk_id))
    return ids


def build_retrieved_artifacts(
    results: list[dict[str, Any]],
    max_preview: int = 200,
) -> list[dict[str, Any]]:
    """Build a compact artifact list from retrieval results for storage."""
    artifacts: list[dict[str, Any]] = []
    for rank, item in enumerate(results, start=1):
        text = item.get("chunk_text", "")
        artifact: dict[str, Any] = {
            "id": str(item.get("id", "")),
            "chunk_text_preview": _truncate_at_boundary(text, max_preview) if text else "",
            "rank": rank,
            "rrf_score": item.get("rrf_score"),
            "rerank_score": item.get("rerank_score"),
            "source_type": item.get("source_type"),
        }
        metadata = item.get("metadata")
        if metadata:
            artifact["metadata"] = metadata
        artifacts.append(artifact)
    return artifacts


def _truncate_at_boundary(text: str, max_len: int) -> str:
    """Truncate text at the last word or sentence boundary within *max_len*."""
    if len(text) <= max_len:
        return text

    truncated = text[:max_len]

    sentence_end = max(
        truncated.rfind(". "),
        truncated.rfind(".\n"),
        truncated.rfind("? "),
        truncated.rfind("! "),
    )
    if sentence_end > max_len * 0.4:
        return truncated[: sentence_end + 1] + " …"

    last_space = truncated.rfind(" ")
    if last_space > max_len * 0.4:
        return truncated[:last_space] + " …"

    return truncated + "…"
