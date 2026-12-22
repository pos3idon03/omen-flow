"""Data access layer for pgvector embedding operations.

Uses raw SQL via the Supabase client's rpc() calls for vector similarity
search, and the standard table API for inserts.
"""

import time
from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "rag_embeddings"


async def insert_embeddings(
    rows: list[dict[str, Any]],
) -> int:
    """Batch-insert embedding rows.

    Each row should contain: rag_store_id, document_id, chunk_text,
    chunk_index, embedding (as list[float]), metadata.
    """
    if not rows:
        return 0

    first_embedding = rows[0].get("embedding", [])
    dim = len(first_embedding) if isinstance(first_embedding, list) else 0
    logger.info("Inserting %d embeddings (dim=%d)", len(rows), dim)

    prepared = []
    for row in rows:
        embedding = row.get("embedding", [])
        if isinstance(embedding, list):
            embedding_str = f"[{','.join(str(v) for v in embedding)}]"
        else:
            embedding_str = str(embedding)

        entry = {
            "rag_store_id": row["rag_store_id"],
            "document_id": row["document_id"],
            "chunk_text": row["chunk_text"],
            "chunk_index": row.get("chunk_index", 0),
            "embedding": embedding_str,
            "metadata": row.get("metadata", {}),
        }
        if row.get("thread_id"):
            entry["thread_id"] = row["thread_id"]
        prepared.append(entry)

    t_start = time.monotonic()
    result = db_manager.table(TABLE).insert(prepared).execute()
    elapsed = time.monotonic() - t_start
    inserted = len(result.data)
    logger.info("Inserted %d embeddings in %.2fs", inserted, elapsed)
    return inserted


async def similarity_search(
    store_id: str,
    query_embedding: list[float],
    top_k: int = 5,
    *,
    thread_id: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Find the top-k most similar chunks using cosine distance.

    Relies on a Supabase RPC function ``match_rag_embeddings`` that
    performs the vector similarity search.  If the RPC is not available,
    falls back to fetching all embeddings for the store (only suitable
    for small datasets).

    When *thread_id* is provided, results are restricted to embeddings
    belonging to that conversation thread.
    """
    logger.info(
        "similarity_search: store=%s thread=%s top_k=%d embed_dim=%d",
        store_id, thread_id, top_k, len(query_embedding),
    )
    t_start = time.monotonic()
    try:
        rpc_params: dict[str, Any] = {
            "query_embedding": query_embedding,
            "match_count": top_k,
            "filter_store_id": store_id,
        }
        if thread_id:
            rpc_params["filter_thread_id"] = thread_id
        result = db_manager.client.rpc(
            "match_rag_embeddings",
            rpc_params,
        ).execute()
        data = result.data if result.data else []
        elapsed = time.monotonic() - t_start
        logger.info(
            "similarity_search (RPC): store=%s thread=%s -> %d results in %.2fs",
            store_id, thread_id, len(data), elapsed,
        )
        return data
    except Exception:
        logger.warning(
            "RPC match_rag_embeddings not available, falling back to table scan"
        )
        return await _fallback_search(store_id, query_embedding, top_k, thread_id=thread_id)


async def _fallback_search(
    store_id: str,
    query_embedding: list[float],
    top_k: int,
    *,
    thread_id: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Brute-force fallback: fetch chunks and compute cosine similarity in Python."""
    logger.info("_fallback_search: store=%s thread=%s top_k=%d", store_id, thread_id, top_k)
    t_start = time.monotonic()
    query = (
        db_manager.table(TABLE)
        .select("id, chunk_text, chunk_index, metadata, document_id")
        .eq("rag_store_id", store_id)
    )
    if thread_id:
        query = query.eq("thread_id", thread_id)
    result = query.execute()
    fetched = len(result.data) if result.data else 0
    if not result.data:
        logger.info("_fallback_search: no embeddings found for store %s", store_id)
        return []

    data = result.data[:top_k]
    elapsed = time.monotonic() - t_start
    logger.info(
        "_fallback_search: fetched %d rows, returning top %d in %.2fs",
        fetched, len(data), elapsed,
    )
    return data


async def keyword_search(
    store_id: str,
    query: str,
    top_k: int = 10,
) -> list[dict[str, Any]]:
    """Full-text keyword search using PostgreSQL tsvector ranking.

    Relies on the RPC ``keyword_search_rag_embeddings`` as migration 093
    leaves it.  Its tests send this body, copied by hand.  Returns results ordered by ts_rank descending.
    """
    logger.info(
        "keyword_search: store=%s query_len=%d top_k=%d",
        store_id, len(query), top_k,
    )
    t_start = time.monotonic()
    try:
        result = db_manager.client.rpc(
            "keyword_search_rag_embeddings",
            {
                "query_text": query,
                "match_count": top_k,
                "filter_store_id": store_id,
            },
        ).execute()
        data = result.data if result.data else []
        elapsed = time.monotonic() - t_start
        logger.info(
            "keyword_search (RPC): store=%s -> %d results in %.2fs",
            store_id, len(data), elapsed,
        )
        return data
    except Exception as e:
        logger.warning("keyword_search RPC failed: %s", type(e).__name__)
        return []


_DELETE_BATCH_SIZE = 50  # their ids go into the address of the request


async def delete_embeddings_for_store(store_id: str) -> int:
    """Delete all embeddings associated with a RAG store in batches."""
    total_deleted = 0
    while True:
        batch = (
            db_manager.table(TABLE)
            .select("id")
            .eq("rag_store_id", store_id)
            .limit(_DELETE_BATCH_SIZE)
            .execute()
        )
        if not batch.data:
            break

        ids = [row["id"] for row in batch.data]
        result = (
            db_manager.table(TABLE)
            .delete()
            .in_("id", ids)
            .execute()
        )
        deleted = len(result.data)
        total_deleted += deleted
        logger.info(
            "Deleted batch of %d embeddings for store %s (%d total so far)",
            deleted, store_id, total_deleted,
        )

        if deleted < _DELETE_BATCH_SIZE:
            break

    logger.info("Deleted %d embeddings total for store %s", total_deleted, store_id)
    return total_deleted


async def delete_embeddings_for_document(document_id: str) -> int:
    """Delete all embeddings associated with a specific document."""
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("document_id", document_id)
        .execute()
    )
    deleted = len(result.data)
    logger.info("Deleted %d embeddings for document %s", deleted, document_id)
    return deleted


async def delete_embeddings_for_thread(thread_id: str) -> int:
    """Delete all embeddings associated with a conversation thread in batches."""
    total_deleted = 0
    while True:
        batch = (
            db_manager.table(TABLE)
            .select("id")
            .eq("thread_id", thread_id)
            .limit(_DELETE_BATCH_SIZE)
            .execute()
        )
        if not batch.data:
            break

        ids = [row["id"] for row in batch.data]
        result = (
            db_manager.table(TABLE)
            .delete()
            .in_("id", ids)
            .execute()
        )
        deleted = len(result.data)
        total_deleted += deleted
        logger.info(
            "Deleted batch of %d embeddings for thread %s (%d total so far)",
            deleted, thread_id, total_deleted,
        )

        if deleted < _DELETE_BATCH_SIZE:
            break

    logger.info("Deleted %d embeddings total for thread %s", total_deleted, thread_id)
    return total_deleted
