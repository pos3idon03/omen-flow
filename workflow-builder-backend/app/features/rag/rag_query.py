"""Hybrid RAG query pipeline with multi-query, RRF fusion, and reranking.

Pipeline stages (each opt-in via config flags):
1. Multi-query expansion  — LLM generates alternative query phrasings
2. Parallel retrieval     — graph + vector + keyword search per query
3. Reciprocal Rank Fusion — merge ranked lists into one scored list
4. LLM reranking          — cross-score fused results for final ordering
5. Context assembly       — build prompt-ready context string
"""

import asyncio
import time
from typing import Any

from app.dal import neo4j_dal, vector_dal
from app.features.rag.embedding_manager import get_query_embedding
from app.features.rag.fusion import reciprocal_rank_fusion, deduplicate_results
from app.features.rag.multi_query import generate_query_variations
from app.features.rag.reranker import rerank
from app.models.rag import MAX_CHUNK_CHARS
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Of each end of a long query: most embedding models take no more. A question often stands before a pasted text, and the
# task of a plan's step after the results of the steps before it.
_QUERY_CHARS = 4_000


def both_ends(query: str) -> str:
    """The query, without the middle of a long one."""
    return query if len(query) <= 2 * _QUERY_CHARS else f"{query[:_QUERY_CHARS]}\n...\n{query[-_QUERY_CHARS:]}"


async def hybrid_search(
    store_id: str,
    query: str,
    *,
    database: str = "neo4j",
    top_k: int = 5,
    use_graph: bool = True,
    use_vector: bool = True,
    embedding_model: str,
    use_keyword: bool = False,
    use_multi_query: bool = False,
    multi_query_count: int = 3,
    multi_query_llm_model: str | None = None,
    use_reranking: bool = False,
    rerank_llm_model: str | None = None,
    rrf_constant: int = 60,
    llm_model: str | None = None,
) -> dict[str, Any]:
    """Execute the full retrieval pipeline.

    Returns a dict with ``graph_context``, ``vector_context``,
    ``keyword_context``, ``fused_results``, and a merged
    ``context_text`` ready for injection into an LLM prompt.
    """
    t_start = time.monotonic()
    logger.info(
        "hybrid_search: store=%s query_len=%d db=%s top_k=%d "
        "graph=%s vector=%s keyword=%s multi_query=%s reranking=%s",
        store_id, len(query), database, top_k,
        use_graph, use_vector, use_keyword, use_multi_query, use_reranking,
    )

    # --- Stage 1: Multi-query expansion ---
    mq_model = multi_query_llm_model or llm_model
    if use_multi_query and mq_model:
        queries = await generate_query_variations(
            query, count=multi_query_count, llm_model=mq_model,
        )
    else:
        queries = [query]

    logger.info("Retrieval queries: %d", len(queries))

    # --- Stage 2: Parallel retrieval per query variation ---
    all_graph: list[dict[str, Any]] = []
    all_vector: list[dict[str, Any]] = []
    all_keyword: list[dict[str, Any]] = []

    retrieval_coros = []
    for q in queries:
        retrieval_coros.append(
            _retrieve_single_query(
                store_id, q,
                database=database,
                top_k=top_k,
                use_graph=use_graph,
                use_vector=use_vector,
                use_keyword=use_keyword,
                embedding_model=embedding_model,
            )
        )
    batch_results = await asyncio.gather(*retrieval_coros)

    for result in batch_results:
        all_graph.extend(result["graph"])
        all_vector.extend(result["vector"])
        all_keyword.extend(result["keyword"])

    # --- Stage 3: Reciprocal Rank Fusion ---
    ranked_lists: list[list[dict[str, Any]]] = []
    if all_vector:
        ranked_lists.append(all_vector)
    if all_keyword:
        ranked_lists.append(all_keyword)
    if all_graph:
        graph_as_chunks = _graph_triples_to_chunks(all_graph)
        ranked_lists.append(graph_as_chunks)

    if ranked_lists:
        fused = reciprocal_rank_fusion(
            ranked_lists, k=rrf_constant, top_k=top_k * 3,
        )
    else:
        fused = []

    if use_multi_query and fused:
        fused = deduplicate_results(fused)

    # --- Stage 4: Reranking ---
    reranked = False
    rr_model = rerank_llm_model or llm_model
    if use_reranking and fused and rr_model:
        fused = await rerank(
            query, fused,
            top_k=top_k,
            llm_model=rr_model,
        )
        reranked = True
    else:
        fused = fused[:top_k]

    # --- Stage 5: Context assembly ---
    context_text = _build_context(all_graph, fused, reranked)

    elapsed = time.monotonic() - t_start
    logger.info(
        "hybrid_search complete: %d graph, %d vector, %d keyword, "
        "%d fused, reranked=%s, context_len=%d in %.2fs",
        len(all_graph), len(all_vector), len(all_keyword),
        len(fused), reranked, len(context_text), elapsed,
    )

    return {
        "graph_context": all_graph,
        "vector_context": all_vector,
        "keyword_context": all_keyword,
        "fused_results": fused,
        "context_text": context_text,
        "metadata": {
            "queries_used": len(queries),
            "reranked": reranked,
            "rrf_constant": rrf_constant,
        },
    }


async def _retrieve_single_query(
    store_id: str,
    query: str,
    *,
    database: str,
    top_k: int,
    use_graph: bool,
    use_vector: bool,
    use_keyword: bool,
    embedding_model: str,
) -> dict[str, list[dict[str, Any]]]:
    """Run graph, vector, and keyword search for a single query in parallel."""
    graph_ctx: list[dict[str, Any]] = []
    vector_ctx: list[dict[str, Any]] = []
    keyword_ctx: list[dict[str, Any]] = []

    coros: list[tuple[str, Any]] = []
    if use_graph:
        coros.append(("graph", neo4j_dal.query_subgraph(
            query, database=database, limit=top_k * 4, store_id=store_id,
        )))
    if use_vector:
        coros.append(("vector", _run_vector_search(
            store_id, query, top_k=top_k, embedding_model=embedding_model,
        )))
    if use_keyword:
        coros.append(("keyword", vector_dal.keyword_search(
            store_id, query, top_k=top_k,
        )))

    if coros:
        labels, tasks = zip(*coros)
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for label, result in zip(labels, results):
            if isinstance(result, Exception):
                logger.error("%s search failed: %s", label, type(result).__name__)
                continue
            if label == "graph":
                graph_ctx = result
            elif label == "vector":
                vector_ctx = result
            elif label == "keyword":
                keyword_ctx = result

    return {"graph": graph_ctx, "vector": vector_ctx, "keyword": keyword_ctx}


async def _run_vector_search(
    store_id: str,
    query: str,
    *,
    top_k: int,
    embedding_model: str,
) -> list[dict[str, Any]]:
    """Embed query then run cosine similarity search."""
    query_embedding = await get_query_embedding(query, embedding_model=embedding_model)
    return await vector_dal.similarity_search(store_id, query_embedding, top_k=top_k)


def _graph_triples_to_chunks(triples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert graph triples into chunk-like dicts for RRF compatibility.

    Each triple gets a synthetic ``chunk_text`` and a stable ``id`` so it
    can participate in fusion alongside vector/keyword results.
    """
    seen: set[str] = set()
    chunks: list[dict[str, Any]] = []
    for t in triples:
        src = t.get("source", "")
        rel = t.get("relationship", "")
        tgt = t.get("target", "")
        if not src or not tgt:
            continue
        key = f"{src}-{rel}-{tgt}"
        if key in seen:
            continue
        seen.add(key)
        text = f"{src} --[{rel}]--> {tgt}" if rel else f"{src} (related to) {tgt}"
        chunks.append({
            "id": f"graph:{key}",
            "chunk_text": text,
            "source_type": "graph",
            "source": src,
            "relationship": rel,
            "target": tgt,
        })
    return chunks


def _build_context(
    graph_ctx: list[dict[str, Any]],
    fused: list[dict[str, Any]],
    reranked: bool,
) -> str:
    """Assemble the final context string from graph triples and fused chunks."""
    parts: list[str] = []

    graph_triples = _dedupe_graph_triples(graph_ctx)
    if graph_triples:
        parts.append("=== Knowledge Graph Context ===")
        parts.extend(graph_triples)

    chunk_parts = []
    for item in fused:
        text = item.get("chunk_text", "")
        if text and item.get("source_type") != "graph":
            score_info = ""
            if reranked and "rerank_score" in item:
                score_info = f" [relevance: {item['rerank_score']:.1f}/10]"
            elif "rrf_score" in item:
                score_info = f" [rrf: {item['rrf_score']:.4f}]"
            chunk_parts.append(f"- {text[:MAX_CHUNK_CHARS]}{score_info}")

    if chunk_parts:
        parts.append("\n=== Relevant Document Chunks ===")
        parts.extend(chunk_parts)

    merged = "\n".join(parts) if parts else ""
    logger.info(
        "_build_context: %d graph lines, %d chunk lines, total=%d chars",
        len(graph_triples), len(chunk_parts), len(merged),
    )
    return merged


def _dedupe_graph_triples(graph_ctx: list[dict[str, Any]]) -> list[str]:
    """Deduplicate and format graph triples into text lines."""
    seen: set[str] = set()
    lines: list[str] = []
    for triple in graph_ctx:
        src = triple.get("source", "")
        rel = triple.get("relationship", "")
        tgt = triple.get("target", "")
        if not src or not tgt:
            continue
        key = f"{src}-{rel}-{tgt}"
        if key in seen:
            continue
        seen.add(key)
        if rel:
            lines.append(f"- {src} --[{rel}]--> {tgt}")
        else:
            lines.append(f"- {src} (related to) {tgt}")
    return lines


async def vector_only_search(
    store_id: str,
    query: str,
    *,
    top_k: int = 5,
    embedding_model: str,
    thread_id: str | None = None,
) -> dict[str, Any]:
    """Vector-only search, optionally scoped to a conversation thread."""
    logger.info(
        "vector_only_search: store=%s thread=%s query_len=%d top_k=%d",
        store_id, thread_id, len(query), top_k,
    )
    t_start = time.monotonic()
    query_embedding = await get_query_embedding(query, embedding_model=embedding_model)
    vector_context = await vector_dal.similarity_search(
        store_id, query_embedding, top_k=top_k, thread_id=thread_id,
    )
    parts: list[str] = []
    for item in vector_context:
        text = item.get("chunk_text", "")
        if not text:
            continue
        metadata = item.get("metadata") or {}
        source = metadata.get("source", "")
        pages = metadata.get("pages")
        header_parts: list[str] = []
        if source:
            header_parts.append(f"Source: {source}")
        if pages:
            header_parts.append(f"Pages: {', '.join(str(p) for p in pages)}")
        header = f"[{' | '.join(header_parts)}]\n" if header_parts else ""
        parts.append(f"{header}{text}")

    elapsed = time.monotonic() - t_start
    logger.info(
        "vector_only_search complete: %d results, context_len=%d chars in %.2fs",
        len(vector_context), sum(len(p) for p in parts), elapsed,
    )
    return {
        "vector_context": vector_context,
        "context_text": "\n\n---\n\n".join(parts),
    }
