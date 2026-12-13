"""arq task: RAG document extraction with progress streaming.

Processes all documents in a RAG store (text extraction, chunking,
embedding, graph building) and publishes granular progress events to
a Redis Stream so the API can serve them via SSE.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from app.dal import neo4j_dal, rag_dal, vector_dal
from app.dal.neo4j_dal import get_database_name
from app.features.rag.document_processor import (
    chunk_text,
    extract_text,
    preprocess_text,
)
from app.features.rag.embedding_manager import embed_and_store_chunks
from app.features.rag.graph_extractor import extract_graph_from_chunks
from app.features.rag.model_resolver import resolve_rag_embedding_model, resolve_rag_llm_model
from app.features.rag.rag_event_stream import (
    clear_cancellation,
    clear_stream,
    is_cancellation_requested,
    publish_event,
)
from app.models.rag import RAGStoreConfig
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def run_rag_extraction(ctx: dict, store_id: str) -> dict[str, Any]:
    """arq entry-point: run full RAG extraction for *store_id*."""
    t_start = time.monotonic()

    await clear_stream(store_id)
    await clear_cancellation(store_id)

    try:
        store = await rag_dal.get_store(store_id)
        if not store:
            logger.warning("Extraction aborted: store %s not found", store_id)
            await publish_event(store_id, {
                "type": "extraction_status",
                "stage": "error",
                "error_message": f"Store {store_id} not found",
            })
            return {"status": "error", "detail": "store not found"}

        config = RAGStoreConfig(**(store.get("config") or {}))
        store_mode = store.get("mode", "graph")
        neo4j_db = get_database_name()
        documents = await rag_dal.list_documents(store_id)

        extraction_llm = await resolve_rag_llm_model(config.extraction_llm_model)
        embedding_model = await resolve_rag_embedding_model(config.embedding_model)

        logger.info(
            "Starting extraction for store %s (name='%s', llm=%s, embed=%s, "
            "chunking=%s/%d/%d, documents=%d)",
            store_id, store.get("name", ""), extraction_llm,
            embedding_model, config.chunking.strategy,
            config.chunking.chunk_size, config.chunking.chunk_overlap,
            len(documents),
        )

        await publish_event(store_id, {
            "type": "extraction_status",
            "stage": "started",
            "document_total": len(documents),
            "config": {
                "llm_model": extraction_llm,
                "embedding_model": embedding_model,
                "chunking_strategy": config.chunking.strategy,
            },
        })

        if store_mode == "graph":
            await neo4j_dal.ensure_constraints(database=neo4j_db)

        all_chunks: list[dict[str, Any]] = []
        processed_doc_count = 0
        doc_durations: list[float] = []

        for idx, doc in enumerate(documents, 1):
            await _check_cancelled(store_id, t_start)

            doc_t = time.monotonic()
            doc_name = doc["filename"]
            doc_total = len(documents)

            if doc_durations:
                avg_doc = sum(doc_durations) / len(doc_durations)
                remaining_docs = doc_total - (idx - 1)
                logger.info(
                    "ETA for remaining %d documents: ~%.0fs (avg %.1fs/doc)",
                    remaining_docs, avg_doc * remaining_docs, avg_doc,
                )

            logger.info(
                "Processing document %d/%d: %s (%d bytes, type=%s)",
                idx, doc_total, doc["id"],
                doc.get("file_size", 0), doc.get("file_type", "unknown"),
            )

            await vector_dal.delete_embeddings_for_document(doc["id"])
            await rag_dal.update_document(doc["id"], {"status": "processing"})

            await publish_event(store_id, {
                "type": "document_progress",
                "stage": "downloading",
                "document_index": idx,
                "document_total": doc_total,
                "document_name": doc_name,
            })

            file_bytes = await _download_document(doc["storage_path"])
            if not file_bytes:
                await rag_dal.update_document(doc["id"], {"status": "error"})
                await publish_event(store_id, {
                    "type": "document_progress",
                    "stage": "error",
                    "document_index": idx,
                    "document_total": doc_total,
                    "document_name": doc_name,
                    "error_message": "Download failed",
                })
                logger.warning("Skipping document %s: download failed", doc["id"])
                continue

            logger.info("Downloaded %s: %d bytes", doc["id"], len(file_bytes))

            await publish_event(store_id, {
                "type": "document_progress",
                "stage": "extracting_text",
                "document_index": idx,
                "document_total": doc_total,
                "document_name": doc_name,
            })

            raw_text = extract_text(file_bytes, doc_name, doc.get("file_type", ""))
            processed_text = preprocess_text(
                raw_text,
                clean_whitespace=config.preprocessing.clean_whitespace,
                remove_stop_words=config.preprocessing.remove_stop_words,
            )
            logger.info(
                "Document %s text: %d chars raw -> %d chars after preprocessing",
                doc["id"], len(raw_text), len(processed_text),
            )

            await publish_event(store_id, {
                "type": "document_progress",
                "stage": "chunking",
                "document_index": idx,
                "document_total": doc_total,
                "document_name": doc_name,
            })

            chunks = chunk_text(
                processed_text,
                strategy=config.chunking.strategy,
                chunk_size=config.chunking.chunk_size,
                chunk_overlap=config.chunking.chunk_overlap,
                semantic_threshold=config.chunking.semantic_threshold,
                source_filename=doc_name,
            )

            await publish_event(store_id, {
                "type": "document_progress",
                "stage": "embedding",
                "document_index": idx,
                "document_total": doc_total,
                "document_name": doc_name,
                "chunk_count": len(chunks),
            })

            embed_t = time.monotonic()
            embedded = await embed_and_store_chunks(
                chunks, store_id, doc["id"],
                embedding_model=embedding_model,
            )
            embed_elapsed = time.monotonic() - embed_t

            await rag_dal.update_document(doc["id"], {
                "status": "indexed",
                "chunk_count": len(chunks),
            })

            all_chunks.extend(chunks)
            processed_doc_count += 1
            doc_elapsed = time.monotonic() - doc_t
            doc_durations.append(doc_elapsed)

            overall_elapsed = time.monotonic() - t_start
            avg_doc_time = sum(doc_durations) / len(doc_durations)
            remaining_docs = doc_total - idx
            doc_eta = avg_doc_time * remaining_docs

            await publish_event(store_id, {
                "type": "document_progress",
                "stage": "indexed",
                "document_index": idx,
                "document_total": doc_total,
                "document_name": doc_name,
                "chunk_count": len(chunks),
                "embeddings_stored": embedded,
                "elapsed_ms": int(doc_elapsed * 1000),
                "overall_elapsed_ms": int(overall_elapsed * 1000),
                "eta_remaining_docs_ms": int(doc_eta * 1000),
            })

            logger.info(
                "Document %d/%d %s complete: %d chunks, %d embeddings "
                "(embed %.1fs, doc total %.1fs) | overall %.1fs | "
                "ETA remaining docs: %.1fs (~%.0fm)",
                idx, doc_total, doc["id"], len(chunks), embedded,
                embed_elapsed, doc_elapsed, overall_elapsed,
                doc_eta, doc_eta / 60,
            )

        await _check_cancelled(store_id, t_start)

        doc_phase_elapsed = time.monotonic() - t_start
        logger.info(
            "Document processing complete: %d/%d docs, %d chunks in %.1fs (%.1fs avg/doc).",
            processed_doc_count, len(documents), len(all_chunks),
            doc_phase_elapsed,
            doc_phase_elapsed / processed_doc_count if processed_doc_count else 0,
        )

        if all_chunks and store_mode == "graph":
            logger.info("Starting graph phase...")
            await neo4j_dal.clear_store_data(store_id, database=neo4j_db)

            graph_t = time.monotonic()
            _prev_triple_count = 0
            _batch_durations: list[float] = []

            async def _graph_progress_callback(
                batch_idx: int, batch_total: int, triple_count: int,
            ) -> None:
                nonlocal _prev_triple_count
                now = time.monotonic()
                batch_elapsed = now - graph_t - sum(_batch_durations)
                _batch_durations.append(batch_elapsed)
                new_triples = triple_count - _prev_triple_count
                _prev_triple_count = triple_count
                avg_batch = sum(_batch_durations) / len(_batch_durations)
                remaining = batch_total - batch_idx
                eta_ms = int(avg_batch * remaining * 1000)

                await publish_event(store_id, {
                    "type": "graph_progress",
                    "stage": "graph_building",
                    "batch_index": batch_idx,
                    "batch_total": batch_total,
                    "triple_count": triple_count,
                    "new_triples": new_triples,
                    "elapsed_ms": int((now - graph_t) * 1000),
                    "eta_ms": eta_ms,
                    "percent": round((batch_idx / batch_total) * 100, 1),
                })

            total_chars = sum(len(c.get("text", "")) for c in all_chunks)
            await publish_event(store_id, {
                "type": "extraction_status",
                "stage": "graph_building",
                "total_chunks": len(all_chunks),
                "total_chars": total_chars,
                "processed_documents": processed_doc_count,
            })

            async def _cancel_check() -> bool:
                return await is_cancellation_requested(store_id)

            await extract_graph_from_chunks(
                all_chunks,
                entity_types=config.ontology.entity_types,
                relationship_types=config.ontology.relationship_types,
                llm_model=extraction_llm,
                embedding_model=embedding_model,
                database=neo4j_db,
                store_id=store_id,
                progress_callback=_graph_progress_callback,
                cancel_check=_cancel_check,
            )

            await neo4j_dal.tag_untagged_nodes(store_id, database=neo4j_db)
            triple_count = await neo4j_dal.get_triple_count(
                database=neo4j_db, store_id=store_id,
            )
            graph_elapsed = time.monotonic() - graph_t
            logger.info(
                "Graph extraction phase complete: %d triples in %.2fs",
                triple_count, graph_elapsed,
            )
            await rag_dal.update_store(store_id, {
                "triple_count": triple_count,
                "status": "ready",
                "updated_at": _utcnow(),
            })
        else:
            triple_count = 0
            if store_mode == "vector":
                logger.info("Vector-only mode; skipping graph extraction")
            else:
                logger.info("No chunks produced; skipping graph extraction")
            await rag_dal.update_store(store_id, {
                "status": "ready",
                "updated_at": _utcnow(),
            })

        total_elapsed = time.monotonic() - t_start
        await publish_event(store_id, {
            "type": "extraction_status",
            "stage": "completed",
            "processed_documents": processed_doc_count,
            "document_total": len(documents),
            "total_chunks": len(all_chunks),
            "triple_count": triple_count,
            "elapsed_ms": int(total_elapsed * 1000),
        })
        await clear_cancellation(store_id)

        logger.info(
            "Extraction complete for store %s: %d docs, %d chunks, %.2fs total",
            store_id, processed_doc_count, len(all_chunks), total_elapsed,
        )
        return {
            "status": "completed",
            "documents": processed_doc_count,
            "chunks": len(all_chunks),
            "triples": triple_count,
        }

    except asyncio.CancelledError:
        total_elapsed = time.monotonic() - t_start
        logger.info(
            "Extraction cancelled for store %s after %.2fs", store_id, total_elapsed,
        )
        await rag_dal.update_store(store_id, {
            "status": "draft",
            "error_message": "Extraction cancelled by user",
            "updated_at": _utcnow(),
        })
        await publish_event(store_id, {
            "type": "extraction_status",
            "stage": "cancelled",
            "elapsed_ms": int(total_elapsed * 1000),
        })
        await clear_cancellation(store_id)
        return {"status": "cancelled"}

    except Exception as e:
        total_elapsed = time.monotonic() - t_start
        logger.error(
            "Extraction failed for store %s after %.2fs: %s",
            store_id, total_elapsed, type(e).__name__,
        )
        await rag_dal.update_store(store_id, {
            "status": "error",
            "error_message": str(e)[:500],
            "updated_at": _utcnow(),
        })
        await publish_event(store_id, {
            "type": "extraction_status",
            "stage": "error",
            "error_message": str(e)[:500],
            "elapsed_ms": int(total_elapsed * 1000),
        })
        await clear_cancellation(store_id)
        return {"status": "error", "detail": str(e)[:500]}


async def _check_cancelled(store_id: str, t_start: float) -> None:
    """Raise ``CancelledError`` if Redis cancel flag is set."""
    if await is_cancellation_requested(store_id):
        elapsed = time.monotonic() - t_start
        logger.info(
            "Extraction cancel detected for store %s after %.2fs",
            store_id, elapsed,
        )
        raise asyncio.CancelledError()


async def _download_document(storage_path: str) -> bytes | None:
    """Download a document from Supabase Storage."""
    try:
        from app.dal.database import db_manager
        bucket = db_manager.client.storage.from_("attachments")
        data = bucket.download(storage_path)
        return data
    except Exception as e:
        logger.error("Failed to download a document: %s", type(e).__name__)
        return None


def _utcnow() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
