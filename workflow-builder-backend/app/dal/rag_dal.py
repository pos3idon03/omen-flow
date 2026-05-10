"""Data access layer for RAG store and document persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

STORES_TABLE = "rag_stores"
DOCS_TABLE = "rag_documents"


async def create_store(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(STORES_TABLE).insert(data).execute()
    return result.data[0]


async def get_store(store_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(STORES_TABLE)
        .select("*")
        .eq("id", store_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_store_by_thread(thread_id: str) -> Optional[dict[str, Any]]:
    """Find an existing document-ingestion store for a conversation thread."""
    result = (
        db_manager.table(STORES_TABLE)
        .select("*")
        .eq("config->>thread_id", thread_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_stores(
    *, include_thread_scoped: bool = True
) -> list[dict[str, Any]]:
    query = (
        db_manager.table(STORES_TABLE)
        .select("*")
        .order("created_at", desc=True)
    )
    if not include_thread_scoped:
        query = query.is_("config->>thread_id", "null")
    result = query.execute()
    return result.data


async def update_store(store_id: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(STORES_TABLE)
        .update(data)
        .eq("id", store_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_store(store_id: str) -> bool:
    result = (
        db_manager.table(STORES_TABLE)
        .delete()
        .eq("id", store_id)
        .execute()
    )
    return len(result.data) > 0


async def create_document(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(DOCS_TABLE).insert(data).execute()
    return result.data[0]


async def get_document(doc_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(DOCS_TABLE)
        .select("*")
        .eq("id", doc_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_documents(store_id: str) -> list[dict[str, Any]]:
    result = (
        db_manager.table(DOCS_TABLE)
        .select("*")
        .eq("rag_store_id", store_id)
        .order("created_at", desc=True)
        .execute()
    )
    return result.data


async def delete_document(doc_id: str) -> bool:
    result = (
        db_manager.table(DOCS_TABLE)
        .delete()
        .eq("id", doc_id)
        .execute()
    )
    return len(result.data) > 0


async def update_document(doc_id: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(DOCS_TABLE)
        .update(data)
        .eq("id", doc_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def increment_store_counters(
    store_id: str,
    *,
    doc_delta: int = 0,
    triple_delta: int = 0,
) -> None:
    """Increment document_count and/or triple_count atomically."""
    store = await get_store(store_id)
    if not store:
        return
    updates: dict[str, Any] = {}
    if doc_delta:
        updates["document_count"] = store.get("document_count", 0) + doc_delta
    if triple_delta:
        updates["triple_count"] = store.get("triple_count", 0) + triple_delta
    if updates:
        await update_store(store_id, updates)
