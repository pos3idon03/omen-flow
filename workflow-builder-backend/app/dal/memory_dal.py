"""Data access layer for workflow long-term memory.

Stores and retrieves distilled memories (lessons, tool patterns, plan outcomes,
domain insights) as pgvector embeddings in Supabase.  Follows the same patterns
as vector_dal.py for consistency.
"""

import time
from typing import Any

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "workflow_memories"
_IDS_IN_A_QUERY = 100  # they go into the address of the request


def _may_be_merged(query: Any) -> Any:
    """Only the memories that consolidation may replace: no pinned one, and none that a person wrote or changed."""
    return query.eq("pinned", False).eq("source", "auto")


async def insert_memories(rows: list[dict[str, Any]]) -> int:
    """Batch-insert memory rows with pre-computed embeddings.

    Each row should contain: org_id, workflow_id, memory_type, scope,
    content, embedding (as list[float]), source_thread_id.
    Optionally includes tool_id for tool-scoped memories.
    """
    if not rows:
        return 0

    prepared = []
    for row in rows:
        embedding = row.get("embedding", [])
        embedding_str: str | None = None
        if isinstance(embedding, list) and embedding:
            embedding_str = f"[{','.join(str(v) for v in embedding)}]"

        entry: dict[str, Any] = {
            "org_id": row["org_id"],
            "memory_type": row["memory_type"],
            "scope": row.get("scope", "workflow"),
            "content": row["content"],
            "embedding": embedding_str,
            "source_thread_id": row.get("source_thread_id", ""),
            "source": row.get("source", "auto"),
            "pinned": row.get("pinned", False),
        }
        if row.get("workflow_id"):
            entry["workflow_id"] = row["workflow_id"]
        if row.get("tool_id"):
            entry["tool_id"] = row["tool_id"]
        prepared.append(entry)

    t_start = time.monotonic()
    result = db_manager.table(TABLE).insert(prepared).execute()
    elapsed = time.monotonic() - t_start
    inserted = len(result.data)
    logger.info("Inserted %d memories in %.2fs", inserted, elapsed)
    return inserted


async def search_memories(
    workflow_id: str,
    org_id: str,
    query_embedding: list[float],
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Find the most relevant memories via cosine similarity.

    Returns memories scoped to the given workflow plus any org-wide memories.
    """
    logger.info(
        "search_memories: workflow=%s org=%s top_k=%d",
        workflow_id, org_id, top_k,
    )
    t_start = time.monotonic()
    try:
        result = db_manager.client.rpc(
            "match_workflow_memories",
            {
                "query_embedding": query_embedding,
                "match_count": top_k,
                "filter_workflow_id": workflow_id,
                "filter_org_id": org_id,
            },
        ).execute()
        data = result.data if result.data else []
        elapsed = time.monotonic() - t_start
        logger.info(
            "search_memories (RPC): workflow=%s -> %d results in %.2fs",
            workflow_id, len(data), elapsed,
        )
        return data
    except Exception:
        logger.warning(
            "RPC match_workflow_memories not available, falling back to table scan",
        )
        return await _fallback_search(workflow_id, org_id, top_k)


async def _fallback_search(
    workflow_id: str,
    org_id: str,
    top_k: int,
) -> list[dict[str, Any]]:
    """Fallback: fetch recent memories without vector ranking."""
    t_start = time.monotonic()
    result = (
        db_manager.table(TABLE)
        .select("id, org_id, workflow_id, memory_type, scope, content, source_thread_id, access_count, pinned, source")
        .or_(
            f"workflow_id.eq.{workflow_id},"
            f"and(org_id.eq.{org_id},scope.eq.org)"
        )
        .order("created_at", desc=True)
        .limit(top_k)
        .execute()
    )
    data = result.data if result.data else []
    elapsed = time.monotonic() - t_start
    logger.info(
        "_fallback_search: workflow=%s -> %d results in %.2fs",
        workflow_id, len(data), elapsed,
    )
    return data


async def list_memories(
    workflow_id: str,
    memory_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List memories for a workflow with optional type filtering and pagination."""
    query = (
        db_manager.table(TABLE)
        .select("id, org_id, workflow_id, memory_type, scope, content, source_thread_id, access_count, pinned, source, created_at")
        .eq("workflow_id", workflow_id)
    )
    if memory_type:
        query = query.eq("memory_type", memory_type)
    query = query.order("created_at", desc=True).range(offset, offset + limit - 1)
    result = query.execute()
    return result.data if result.data else []


async def delete_memory(memory_id: str) -> bool:
    """Delete a single memory by ID. Returns True if a row was deleted."""
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", memory_id)
        .execute()
    )
    return bool(result.data)


async def count_mergeable_memories(workflow_id: str) -> int:
    """Count the memories of a workflow that may be merged (used for consolidation threshold)."""
    result = (
        _may_be_merged(db_manager.table(TABLE).select("id", count="exact"))
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return result.count if result.count is not None else 0


async def get_mergeable_memories(workflow_id: str) -> list[dict[str, Any]]:
    """Fetch the memories of a workflow that may be merged (used during consolidation)."""
    result = (
        _may_be_merged(db_manager.table(TABLE).select("*"))
        .eq("workflow_id", workflow_id)
        .order("created_at")
        .execute()
    )
    return result.data if result.data else []


async def delete_merged_memories(memory_ids: list[str]) -> int:
    """Delete merged memories, but none that a person has pinned or changed meanwhile."""
    deleted = 0
    for start in range(0, len(memory_ids), _IDS_IN_A_QUERY):
        ids = memory_ids[start:start + _IDS_IN_A_QUERY]
        result = _may_be_merged(db_manager.table(TABLE).delete()).in_("id", ids).execute()
        deleted += len(result.data)
    logger.info("Deleted %d memories", deleted)
    return deleted


async def update_memory(memory_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
    """Update a memory row and return the updated record (or None if not found)."""
    result = (
        db_manager.table(TABLE)
        .update(updates)
        .eq("id", memory_id)
        .execute()
    )
    if result.data:
        return result.data[0]
    return None


async def get_pinned_memories(
    workflow_id: str,
    org_id: str,
) -> list[dict[str, Any]]:
    """Return all pinned memories for a workflow (and org-wide pinned ones)."""
    result = (
        db_manager.table(TABLE)
        .select("id, org_id, workflow_id, memory_type, scope, content, source_thread_id, access_count, pinned, source")
        .eq("pinned", True)
        .or_(
            f"workflow_id.eq.{workflow_id},"
            f"and(org_id.eq.{org_id},scope.eq.org)"
        )
        .order("created_at", desc=True)
        .execute()
    )
    return result.data if result.data else []


async def increment_access_count(memory_ids: list[str]) -> None:
    """Bump access_count for retrieved memories to track usefulness."""
    if not memory_ids:
        return
    for mid in memory_ids:
        try:
            db_manager.client.rpc(
                "bump_memory_access",
                {"mid": str(mid)},
            ).execute()
        except Exception as exc:
            logger.debug("Failed to increment access_count for %s: %s", mid, type(exc).__name__)
    logger.info("Incremented access_count for %d memories", len(memory_ids))


# ---------------------------------------------------------------------------
# Tool-scoped memory queries
# ---------------------------------------------------------------------------

async def search_tool_memories(
    tool_ids: list[str],
    org_id: str,
    query_embedding: list[float],
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Find the most relevant tool-scoped memories via cosine similarity."""
    if not tool_ids:
        return []
    logger.info(
        "search_tool_memories: tools=%s org=%s top_k=%d",
        tool_ids, org_id, top_k,
    )
    t_start = time.monotonic()
    try:
        result = db_manager.client.rpc(
            "match_tool_memories",
            {
                "query_embedding": query_embedding,
                "match_count": top_k,
                "filter_tool_ids": tool_ids,
            },
        ).execute()
        data = result.data if result.data else []
        elapsed = time.monotonic() - t_start
        logger.info(
            "search_tool_memories (RPC): %d tools -> %d results in %.2fs",
            len(tool_ids), len(data), elapsed,
        )
        return data
    except Exception:
        logger.warning(
            "RPC match_tool_memories not available, falling back to table scan",
        )
        return await _fallback_tool_search(tool_ids, top_k)


async def _fallback_tool_search(
    tool_ids: list[str],
    top_k: int,
) -> list[dict[str, Any]]:
    """Fallback: fetch recent tool memories without vector ranking."""
    t_start = time.monotonic()
    result = (
        db_manager.table(TABLE)
        .select("id, org_id, workflow_id, tool_id, memory_type, scope, content, source_thread_id, access_count, pinned, source")
        .in_("tool_id", tool_ids)
        .order("created_at", desc=True)
        .limit(top_k)
        .execute()
    )
    data = result.data if result.data else []
    elapsed = time.monotonic() - t_start
    logger.info(
        "_fallback_tool_search: %d tools -> %d results in %.2fs",
        len(tool_ids), len(data), elapsed,
    )
    return data


async def get_pinned_tool_memories(
    tool_ids: list[str],
    org_id: str,
) -> list[dict[str, Any]]:
    """Return all pinned memories scoped to the given tools."""
    if not tool_ids:
        return []
    result = (
        db_manager.table(TABLE)
        .select("id, org_id, workflow_id, tool_id, memory_type, scope, content, source_thread_id, access_count, pinned, source")
        .eq("pinned", True)
        .in_("tool_id", tool_ids)
        .order("created_at", desc=True)
        .execute()
    )
    return result.data if result.data else []


async def list_tool_memories(
    tool_id: str,
    memory_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List memories for a specific tool with optional type filtering."""
    query = (
        db_manager.table(TABLE)
        .select("id, org_id, workflow_id, tool_id, memory_type, scope, content, source_thread_id, access_count, pinned, source, created_at")
        .eq("tool_id", tool_id)
    )
    if memory_type:
        query = query.eq("memory_type", memory_type)
    query = query.order("created_at", desc=True).range(offset, offset + limit - 1)
    result = query.execute()
    return result.data if result.data else []


async def count_mergeable_tool_memories(tool_id: str) -> int:
    """Count the memories of a tool that may be merged (used for consolidation threshold)."""
    result = (
        _may_be_merged(db_manager.table(TABLE).select("id", count="exact"))
        .eq("tool_id", tool_id)
        .execute()
    )
    return result.count if result.count is not None else 0


async def get_mergeable_tool_memories(tool_id: str) -> list[dict[str, Any]]:
    """Fetch the memories of a tool that may be merged (used during consolidation)."""
    result = (
        _may_be_merged(db_manager.table(TABLE).select("*"))
        .eq("tool_id", tool_id)
        .order("created_at")
        .execute()
    )
    return result.data if result.data else []
