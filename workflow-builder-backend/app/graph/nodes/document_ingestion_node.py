"""DocumentIngestionNode: pre-processes documents and stores vectors in Supabase.

Vectors are scoped by ``thread_id`` so that subsequent messages within the
same conversation can retrieve previously ingested documents.  A persistent
RAG store is created per thread and reused across runs; downstream agents
receive a retrieval tool that filters by ``thread_id``.
"""

import os
import re
import uuid
from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage

from app.dal import rag_dal, vector_dal
from app.features.rag.document_processor import (
    chunk_text,
    chunk_text_sheet_aware,
    extract_text,
    preprocess_text,
)
from app.features.rag.embedding_manager import embed_and_store_chunks
from app.features.rag.model_resolver import resolve_rag_embedding_model
from app.graph.state import WorkflowState
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_for_mcp

logger = get_logger(__name__)

DOC_INGESTION_STATE_KEY = "__doc_ingestion__"

_SHARED_VOLUME_DIR = os.getenv("SHARED_FILES_DIR", "/app/data/shared")

_EXCEL_MIMES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
}

_MIME_BY_EXT: dict[str, str] = {
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".ppt": "application/vnd.ms-powerpoint",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".csv": "text/csv",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


async def create_document_ingestion_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that ingests documents into an ephemeral RAG store."""
    embedding_model_cfg: str | None = config.get("embedding_model")
    chunking_strategy: str = config.get("chunking_strategy", "section")
    chunk_size: int = config.get("chunk_size", 2000)
    chunk_overlap: int = config.get("chunk_overlap", 200)
    node_name: str = config.get("node_name", "document_ingestion")

    embedding_model = await resolve_rag_embedding_model(embedding_model_cfg)

    async def document_ingestion_node(state: WorkflowState) -> dict[str, Any]:
        messages = list(state.get("messages", []))
        run_id = state.get("run_id", f"run_{uuid.uuid4().hex[:12]}")
        thread_id = state.get("thread_id", "")

        attachments = _extract_attachments(messages)
        if not attachments:
            logger.warning(
                "DocumentIngestion '%s': no attachments found in messages",
                node_name,
            )
            response = AIMessage(
                content="No documents found to ingest.",
            )
            response.additional_kwargs["agent"] = node_name
            return {"messages": [response]}

        store, reused = await _get_or_create_thread_store(
            thread_id=thread_id,
            run_id=run_id,
            embedding_model=embedding_model,
            chunking_strategy=chunking_strategy,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        store_id = store["id"]
        logger.info(
            "DocumentIngestion '%s': %s store %s for thread %s (%d attachments)",
            node_name,
            "reusing" if reused else "created",
            store_id, thread_id, len(attachments),
        )

        total_chunks = 0
        processed_docs = 0

        for att in attachments:
            filename = att.get("original_name", att.get("filename", "unknown"))

            pre_extracted = att.get("pre_extracted_text")
            if pre_extracted and pre_extracted.strip():
                logger.info(
                    "DocumentIngestion '%s': using pre-extracted text for '%s' (%d chars)",
                    node_name, filename, len(pre_extracted),
                )
                processed_text = preprocess_text(pre_extracted, clean_whitespace=True)
                content_type = _resolve_content_type(att, filename)
                file_bytes = pre_extracted.encode("utf-8")
            else:
                file_bytes_raw = await _get_attachment_bytes(att)
                if file_bytes_raw is None:
                    logger.warning(
                        "DocumentIngestion '%s': could not retrieve bytes for '%s'",
                        node_name, filename,
                    )
                    continue

                content_type = _resolve_content_type(att, filename)
                raw_text = extract_text(file_bytes_raw, filename, content_type)
                if not raw_text.strip():
                    logger.warning(
                        "DocumentIngestion '%s': no text extracted from '%s'",
                        node_name, filename,
                    )
                    continue

                processed_text = preprocess_text(raw_text, clean_whitespace=True)
                file_bytes = file_bytes_raw

            if content_type in _EXCEL_MIMES and chunking_strategy != "semantic":
                chunks = chunk_text_sheet_aware(
                    processed_text,
                    chunk_size=chunk_size,
                    chunk_overlap=chunk_overlap,
                    source_filename=filename,
                )
            else:
                chunks = chunk_text(
                    processed_text,
                    strategy=chunking_strategy,
                    chunk_size=chunk_size,
                    chunk_overlap=chunk_overlap,
                    source_filename=filename,
                )

            if not chunks:
                continue

            doc_record = await rag_dal.create_document({
                "rag_store_id": store_id,
                "filename": filename,
                "file_type": content_type,
                "file_size": len(file_bytes),
                "status": "indexed",
                "chunk_count": len(chunks),
            })

            embedded = await embed_and_store_chunks(
                chunks,
                store_id,
                doc_record["id"],
                embedding_model=embedding_model,
                thread_id=thread_id or None,
            )
            total_chunks += embedded
            processed_docs += 1

            logger.info(
                "DocumentIngestion '%s': indexed '%s' -> %d chunks (%d embeddings)",
                node_name, filename, len(chunks), embedded,
            )

        await rag_dal.update_store(store_id, {
            "status": "ready",
            "document_count": processed_docs,
        })

        summary = (
            f"Ingested {processed_docs} document(s) into knowledge store "
            f"({total_chunks} chunks indexed, thread={thread_id}). "
            f"Downstream agents can query this store using the "
            f"query_workflow_documents tool."
        )
        response = AIMessage(content=summary)
        response.additional_kwargs["agent"] = node_name

        return {
            "messages": [response],
            "agent_data": {
                DOC_INGESTION_STATE_KEY: {
                    "store_id": store_id,
                    "embedding_model": embedding_model,
                    "thread_id": thread_id,
                    "document_count": processed_docs,
                    "chunk_count": total_chunks,
                },
            },
        }

    return document_ingestion_node


async def _get_or_create_thread_store(
    *,
    thread_id: str,
    run_id: str,
    embedding_model: str,
    chunking_strategy: str,
    chunk_size: int,
    chunk_overlap: int,
) -> tuple[dict[str, Any], bool]:
    """Return an existing store for the thread or create a new one.

    Returns a (store_dict, reused) tuple where *reused* is True when an
    existing store was found.
    """
    if thread_id:
        existing = await rag_dal.get_store_by_thread(thread_id)
        if existing:
            if existing.get("status") != "ready":
                await rag_dal.update_store(existing["id"], {"status": "processing"})
            else:
                await rag_dal.update_store(existing["id"], {"status": "processing"})
            return existing, True

    store_name = f"thread_{thread_id}" if thread_id else f"ephemeral_{run_id}"
    store = await rag_dal.create_store({
        "name": store_name,
        "description": f"Document store for thread {thread_id}" if thread_id else f"Ephemeral store for run {run_id}",
        "status": "processing",
        "config": {
            "embedding_model": embedding_model,
            "chunking": {
                "strategy": chunking_strategy,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
            },
            "ephemeral": not bool(thread_id),
            "thread_id": thread_id,
            "run_id": run_id,
        },
    })
    return store, False


def _extract_attachments(messages: list[Any]) -> list[dict[str, Any]]:
    """Extract attachment metadata from HumanMessage content."""
    attachments: list[dict[str, Any]] = []
    for msg in messages:
        if not isinstance(msg, HumanMessage):
            continue
        content = msg.content
        if isinstance(content, str):
            _collect_shared_file_refs(content, attachments)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    _collect_shared_file_refs(block.get("text", ""), attachments)
    return attachments


_ATTACHMENT_PATTERNS = [
    re.compile(
        r"\[(?:PDF|Word|Excel|PowerPoint|Image).*?'([^']+)'.*?"
        r"(?:document_id:\s*(\S+)|shared_filename:\s*(\S+))",
        re.IGNORECASE,
    ),
    re.compile(
        r"\[(?:Excel file content|PowerPoint content|PDF content|Word document content)"
        r"\s*[–—-]\s*([^\]]+)\]",
        re.IGNORECASE,
    ),
]

_FILE_URL_RE = re.compile(r"storage_path='([^']+)'")
_SHARED_FNAME_RE = re.compile(r"shared_filename:\s*(.+?)(?=,\s*uri:|[]\"]|$)")
_DOC_ID_RE = re.compile(r"document_id:\s*(\S+)")

_INLINE_TEXT_RE = re.compile(
    r"\[(?:OCR text extracted from|Excel file content\s*[–—-]|"
    r"PowerPoint content\s*[–—-]|PDF content\s*[–—-]|"
    r"Word document content\s*[–—-])\s*([^\]]+)\]:\n([\s\S]*?)(?=\n\[|\Z)",
)


def _collect_shared_file_refs(text: str, out: list[dict[str, Any]]) -> None:
    """Parse attachment references from message text and append to *out*."""
    seen_names: set[str] = set()

    inline_text_by_name: dict[str, str] = {}
    for m in _INLINE_TEXT_RE.finditer(text):
        fname = m.group(1).strip()
        inline_text_by_name[fname] = m.group(2).strip()

    for m in _SHARED_FNAME_RE.finditer(text):
        raw_fname = m.group(1).strip()
        if not raw_fname:
            continue
        try:
            fname = sanitize_for_mcp(raw_fname)
        except ValueError:
            logger.warning(
                "Skipping attachment with unsanitizable filename: %r",
                raw_fname,
            )
            continue
        if fname not in seen_names:
            seen_names.add(fname)
            entry: dict[str, Any] = {"shared_filename": fname, "original_name": raw_fname}
            if raw_fname in inline_text_by_name:
                entry["pre_extracted_text"] = inline_text_by_name[raw_fname]
            elif fname in inline_text_by_name:
                entry["pre_extracted_text"] = inline_text_by_name[fname]
            out.append(entry)

    for m in _DOC_ID_RE.finditer(text):
        doc_id = m.group(1).rstrip("]),\"'")
        if doc_id:
            out.append({"document_id": doc_id})

    for m in _FILE_URL_RE.finditer(text):
        path = m.group(1)
        fname = os.path.basename(path)
        if fname and fname not in seen_names:
            seen_names.add(fname)
            entry = {"storage_path": path, "original_name": fname}
            if fname in inline_text_by_name:
                entry["pre_extracted_text"] = inline_text_by_name[fname]
            out.append(entry)

    for fname, extracted in inline_text_by_name.items():
        if fname not in seen_names:
            seen_names.add(fname)
            out.append({
                "original_name": fname,
                "pre_extracted_text": extracted,
            })


async def _get_attachment_bytes(att: dict[str, Any]) -> bytes | None:
    """Retrieve file bytes from shared volume or Supabase storage."""
    shared_fname = att.get("shared_filename")
    if shared_fname:
        shared_path = os.path.join(_SHARED_VOLUME_DIR, shared_fname)
        resolved = os.path.realpath(shared_path)
        if not resolved.startswith(os.path.realpath(_SHARED_VOLUME_DIR) + os.sep):
            logger.warning("Path traversal blocked: %s", shared_path)
        elif os.path.isfile(resolved):
            try:
                with open(resolved, "rb") as f:
                    return f.read()
            except Exception as exc:
                logger.warning("Failed to read shared file %s: %s", shared_path, exc)

    storage_path = att.get("storage_path")
    if storage_path:
        try:
            from app.dal import storage_dal
            return await storage_dal.download_file(storage_path)
        except Exception as exc:
            logger.warning("Failed to download from storage %s: %s", storage_path, exc)

    doc_id = att.get("document_id")
    if doc_id:
        try:
            import httpx
            url = os.getenv("DOCUMENTS_READER_URL", "http://documents-reader:8030").rstrip("/")
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.get(f"{url}/pdf/{doc_id}/download")
                resp.raise_for_status()
                return resp.content
        except Exception as exc:
            logger.warning("Failed to download document %s: %s", doc_id, exc)

    return None


def _resolve_content_type(att: dict[str, Any], filename: str) -> str:
    """Determine MIME type from attachment metadata or file extension."""
    mime = att.get("mime_type") or att.get("file_type")
    if mime and "/" in mime:
        return mime
    ext = os.path.splitext(filename)[1].lower()
    return _MIME_BY_EXT.get(ext, "application/octet-stream")
