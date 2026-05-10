"""Reciprocal Rank Fusion (RRF) for merging multiple ranked retrieval lists.

RRF assigns each document a score:  score(d) = SUM(1 / (k + rank_i(d)))
where the sum is over every ranked list that contains *d* and rank_i(d) is
the 1-based rank of *d* in list *i*.  The constant *k* (default 60)
dampens the influence of high-rank positions.

Reference: Cormack, Clarke & Buettcher, "Reciprocal Rank Fusion
outperforms Condorcet and individual Rank Learning Methods", SIGIR 2009.
"""

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


def reciprocal_rank_fusion(
    ranked_lists: list[list[dict[str, Any]]],
    *,
    k: int = 60,
    id_key: str = "id",
    top_k: int | None = None,
) -> list[dict[str, Any]]:
    """Fuse multiple ranked result lists into a single ranked list via RRF.

    Parameters
    ----------
    ranked_lists:
        Each inner list is a retrieval result set ordered by relevance
        (best first).  Items must contain at least an ``id`` field (or
        the key specified by *id_key*) for deduplication.
    k:
        RRF smoothing constant. Higher values reduce the gap between
        high-rank and low-rank positions.
    id_key:
        Dict key used to identify unique documents across lists.
    top_k:
        If set, return only the top-K results after fusion.

    Returns
    -------
    A single list of dicts sorted by descending RRF score.  Each dict
    is augmented with an ``rrf_score`` field.
    """
    scores: dict[str, float] = {}
    docs: dict[str, dict[str, Any]] = {}

    total_items = 0
    for list_idx, ranked_list in enumerate(ranked_lists):
        for rank, item in enumerate(ranked_list, start=1):
            doc_id = item.get(id_key)
            if doc_id is None:
                doc_id = _fallback_id(item)
            doc_id = str(doc_id)

            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
            if doc_id not in docs:
                docs[doc_id] = dict(item)
            total_items += 1

    for doc_id, doc in docs.items():
        doc["rrf_score"] = scores[doc_id]

    fused = sorted(docs.values(), key=lambda d: d.get("rrf_score", 0.0), reverse=True)

    if top_k is not None:
        fused = fused[:top_k]

    logger.info(
        "RRF fusion: %d lists, %d total items -> %d unique docs (returning %d)",
        len(ranked_lists), total_items, len(docs), len(fused),
    )
    return fused


def _fallback_id(item: dict[str, Any]) -> str:
    """Derive a stable ID when the standard key is missing."""
    text = item.get("chunk_text", "")
    if text:
        return f"chunk:{hash(text)}"
    source = item.get("source", "")
    rel = item.get("relationship", "")
    target = item.get("target", "")
    if source or target:
        return f"triple:{source}:{rel}:{target}"
    return f"unknown:{id(item)}"


def deduplicate_results(
    results: list[dict[str, Any]],
    *,
    id_key: str = "id",
) -> list[dict[str, Any]]:
    """Remove duplicate documents across multi-query result batches.

    Keeps the first (highest-scored) occurrence of each document.
    """
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for item in results:
        doc_id = str(item.get(id_key) or _fallback_id(item))
        if doc_id not in seen:
            seen.add(doc_id)
            unique.append(item)
    return unique
