"""RAG store orchestration: CRUD, document processing, extraction triggers.

Extraction is dispatched to the arq worker via ``queue_manager`` and
progress is streamed through Redis Streams (see ``rag_event_stream``).
"""

import json
from datetime import datetime, timezone
from typing import Any

from app.dal import rag_dal, neo4j_dal, vector_dal
from app.dal.neo4j_dal import get_database_name
from app.dal import storage_dal
from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.rag.document_processor import validate_rag_file
from app.models.rag import RAGStoreConfig
from app.features.rag.rag_event_stream import (
    request_cancellation as _request_cancellation,
    clear_cancellation as _clear_cancellation,
    get_extraction_progress,
)
from app.utils.errors import ConversationNotFoundError, WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)

_OF_A_RUN = ("thread_id", "run_id", "ephemeral")  # in the config of a store that a run made: no request changes them


def _thread_of(store: dict[str, Any]) -> str | None:
    """The conversation whose files this store holds. None for a knowledge base that everybody may use."""
    config = store.get("config")
    return config.get("thread_id") if isinstance(config, dict) else None


class StoreNotFoundError(WorkflowBuilderError):
    """It does not exist, or the caller may not know that it does."""

    def __init__(self) -> None:
        super().__init__("RAG store not found", status_code=404)


async def require_store(store_id: str, ctx: AuthContext) -> None:
    """``StoreNotFoundError`` unless there is such a store, and the caller may read the conversation it is from."""
    store = await rag_dal.get_store(store_id)
    if not store:
        raise StoreNotFoundError()
    thread_id = _thread_of(store)
    if thread_id is None or ctx.can_manage_roles():
        return
    if not thread_id:  # made by a run without a conversation
        raise StoreNotFoundError()
    try:
        await ownership.require(thread_id, ctx)
    except ConversationNotFoundError:
        raise StoreNotFoundError() from None


async def create_store(
    name: str,
    description: str,
    config: dict[str, Any],
    mode: str = "graph",
) -> dict[str, Any]:
    """Create a new RAG store record."""
    store_config = RAGStoreConfig(**config) if config else RAGStoreConfig()

    data: dict[str, Any] = {
        "name": name,
        "description": description,
        "mode": mode,
        "status": "draft",
        "config": json.loads(store_config.model_dump_json()),
    }
    if mode == "graph":
        data["neo4j_database"] = get_database_name()

    store = await rag_dal.create_store(data)
    logger.info("Created RAG store '%s' (id=%s, mode=%s)", name, store["id"], mode)
    return store


async def get_store(store_id: str) -> dict[str, Any] | None:
    """Get a RAG store with its documents."""
    store = await rag_dal.get_store(store_id)
    if not store:
        return None
    documents = await rag_dal.list_documents(store_id)
    store["documents"] = documents
    return store


async def list_stores(ctx: AuthContext, *, include_thread_scoped: bool) -> list[dict[str, Any]]:
    """The knowledge bases, and on request those of the conversations that the caller may read."""
    stores = await rag_dal.list_stores(include_thread_scoped=include_thread_scoped)
    if ctx.can_manage_roles():
        return stores
    threads = {thread_id for store in stores if (thread_id := _thread_of(store))}
    usable = {None, *(await ownership.only_usable(list(threads), ctx) if threads else ())}
    return [store for store in stores if _thread_of(store) in usable]


async def update_store(store_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
    updates: dict[str, Any] = {}
    if "name" in data and data["name"] is not None:
        updates["name"] = data["name"]
    if "description" in data and data["description"] is not None:
        updates["description"] = data["description"]
    if "config" in data and data["config"] is not None:
        RAGStoreConfig(**data["config"])  # ValueError when it makes no sense
        store = await rag_dal.get_store(store_id)
        saved = (store or {}).get("config") or {}
        updates["config"] = {key: value for key, value in data["config"].items() if key not in _OF_A_RUN}
        updates["config"] |= {key: saved[key] for key in _OF_A_RUN if key in saved}
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    return await rag_dal.update_store(store_id, updates)


async def delete_store(store_id: str) -> bool:
    """Delete a RAG store, its Neo4j data, and all embeddings."""
    store = await rag_dal.get_store(store_id)
    if not store:
        return False

    if store.get("status") == "processing":
        await _request_cancellation(store_id)

    neo4j_db = get_database_name()
    try:
        await neo4j_dal.clear_store_data(store_id, database=neo4j_db)
    except Exception as e:
        logger.warning("Failed to clear Neo4j data for store %s: %s", store_id, e)

    try:
        await vector_dal.delete_embeddings_for_store(store_id)
    except Exception as e:
        logger.warning("Failed to delete embeddings for store %s: %s", store_id, e)

    documents = await rag_dal.list_documents(store_id)
    for doc in documents:
        if doc.get("storage_path"):
            try:
                await storage_dal.delete_file(doc["storage_path"])
            except Exception:
                pass

    return await rag_dal.delete_store(store_id)


async def upload_document(
    store_id: str,
    file_bytes: bytes,
    filename: str,
    content_type: str,
) -> dict[str, Any]:
    """Upload and register a document for a RAG store."""
    error = validate_rag_file(content_type, len(file_bytes))
    if error:
        raise ValueError(error)

    store = await rag_dal.get_store(store_id)
    if not store:
        raise ValueError(f"RAG store {store_id} not found")

    storage_result = await storage_dal.upload_file(
        file_bytes, filename, content_type, folder=f"rag/{store_id}",
    )

    doc_data = {
        "rag_store_id": store_id,
        "filename": filename,
        "file_type": content_type,
        "file_size": len(file_bytes),
        "storage_path": storage_result["path"],
        "status": "uploaded",
    }
    doc = await rag_dal.create_document(doc_data)
    await rag_dal.increment_store_counters(store_id, doc_delta=1)

    logger.info(
        "Uploaded document '%s' to store %s (%d bytes, type=%s)",
        filename, store_id, len(file_bytes), content_type,
    )
    return doc


async def delete_document(store_id: str, doc_id: str) -> bool:
    doc = await rag_dal.get_document(doc_id)
    if not doc or doc.get("rag_store_id") != store_id:
        return False

    if doc.get("storage_path"):
        try:
            await storage_dal.delete_file(doc["storage_path"])
        except Exception:
            pass

    await vector_dal.delete_embeddings_for_document(doc_id)
    deleted = await rag_dal.delete_document(doc_id)
    if deleted:
        await rag_dal.increment_store_counters(store_id, doc_delta=-1)
    return deleted


async def trigger_extraction(store_id: str) -> dict[str, Any]:
    """Enqueue the graph extraction pipeline on the arq worker."""
    from app.features.queue.queue_manager import enqueue_rag_extraction

    store = await rag_dal.get_store(store_id)
    if not store:
        raise ValueError(f"RAG store {store_id} not found")

    if store.get("status") == "processing":
        logger.info("Extraction already running for store %s", store_id)
        return {"status": "already_running"}

    logger.info(
        "Triggering extraction for store %s (name='%s')",
        store_id, store.get("name", ""),
    )

    await rag_dal.update_store(store_id, {
        "status": "processing",
        "error_message": None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })

    try:
        result = await enqueue_rag_extraction(store_id)
    except Exception:
        # "processing" would refuse every further try.
        await rag_dal.update_store(store_id, {"status": "error", "error_message": "The extraction could not be queued."})
        raise
    return {"status": "started", "job_id": result.get("job_id")}


async def get_status(store_id: str) -> dict[str, Any] | None:
    store = await rag_dal.get_store(store_id)
    if not store:
        return None
    return {
        "id": store["id"],
        "status": store.get("status", "unknown"),
        "document_count": store.get("document_count", 0),
        "triple_count": store.get("triple_count", 0),
        "error_message": store.get("error_message"),
    }


async def cancel_extraction(store_id: str) -> dict[str, Any]:
    """Request cancellation of a running extraction via Redis.

    The worker checks the cancel flag between processing stages and
    will stop at the next checkpoint.
    """
    store = await rag_dal.get_store(store_id)
    if not store or store.get("status") != "processing":
        return {"status": "not_running"}

    logger.info("Requesting cancellation of extraction for store %s", store_id)
    await _request_cancellation(store_id)
    return {"status": "cancel_requested"}


async def get_extraction_progress_detail(store_id: str) -> dict[str, Any] | None:
    """Get the latest extraction progress event from Redis Stream."""
    return await get_extraction_progress(store_id)
