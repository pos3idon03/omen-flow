"""RAG-based SOUL context retrieval for workflow and agent execution.

Replaces the LLM-based summarisation approach with pre-computed
embeddings.  At SOUL-save time the content is chunked (section-aware,
1000 chars, 100 overlap) and embedded into a dedicated store/thread.
At execution time a short SOUL is given whole.  For a long one, deterministic
intent-based queries are derived from the workflow manifest and used for
fast vector retrieval.
"""

from __future__ import annotations

import asyncio
import re
import time
from contextlib import contextmanager
from typing import Any

from app.dal import rag_dal, vector_dal
from app.features.rag.document_processor import chunk_text
from app.features.rag.embedding_manager import (
    embed_and_store_chunks,
    generate_embeddings,
)
from app.features.settings.settings_manager import (
    SOUL_SECTIONS,
    get_soul_description,
    get_system_embedding_model_string,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _get_tracer():
    try:
        from opentelemetry import trace as otel_trace
        return otel_trace.get_tracer("soul_rag")
    except ImportError:
        return None


@contextmanager
def _noop_span():
    yield None

_SOUL_STORE_NAME = "__soul_store__"
_SOUL_THREAD_ID = "__soul_thread__"
_SOUL_DOC_FILENAME = "__soul_document__"

_CHUNK_SIZE = 1000
_CHUNK_OVERLAP = 100
_DEFAULT_TOP_K = 5
_MAX_QUERIES = 4
_MIN_SIMILARITY = 0.3
WHOLE_UP_TO = 6000  # characters: a search gives about 5000, so up to here it costs time and can leave parts out

# ── Intent mapping table ───────────────────────────────────────────────
# Each entry: (frozenset of trigger keywords, query template)
_INTENT_MAP: list[tuple[frozenset[str], str]] = [
    (
        frozenset({
            "email", "message", "write", "draft", "compose", "communicate",
            "reply", "send", "letter", "memo", "notify", "notification",
        }),
        "Voice, tone, and style for company communications",
    ),
    (
        frozenset({
            "search", "find", "locate", "research", "investigate", "lookup",
            "discover", "explore", "query", "fetch", "retrieve", "gather",
        }),
        "Company industry, location, and operational context",
    ),
    (
        frozenset({
            "document", "report", "create", "generate", "produce", "build",
            "presentation", "slide", "spreadsheet", "template", "format",
        }),
        "Company identity, branding guidelines, and document standards",
    ),
    (
        frozenset({
            "customer", "client", "support", "service", "ticket", "helpdesk",
            "complaint", "feedback", "satisfaction", "onboarding", "user",
        }),
        "Company values, customer service standards, and cultural context",
    ),
    (
        frozenset({
            "plan", "strategy", "decide", "evaluate", "analyze", "analyse",
            "assess", "recommend", "prioritize", "forecast", "budget",
        }),
        "Company vision, mission, north star, and strategic priorities",
    ),
    (
        frozenset({
            "process", "workflow", "procedure", "operate", "compliance",
            "policy", "rule", "guideline", "escalat", "approval", "audit",
        }),
        "Operational logic, standard procedures, and compliance rules",
    ),
]

_FALLBACK_QUERY = "Company overview and key facts"

_WORD_RE = re.compile(r"[a-z]{3,}")


# ═══════════════════════════════════════════════════════════════════════
# Write-time: chunk and embed SOUL content
# ═══════════════════════════════════════════════════════════════════════

async def _get_or_create_soul_store() -> dict[str, Any]:
    """Return the dedicated SOUL RAG store, creating it if missing."""
    from app.dal.database import db_manager

    result = (
        db_manager.table("rag_stores")
        .select("*")
        .eq("name", _SOUL_STORE_NAME)
        .limit(1)
        .execute()
    )
    if result.data:
        return result.data[0]

    store = await rag_dal.create_store({
        "name": _SOUL_STORE_NAME,
        "description": "Auto-managed store for SOUL context embeddings",
        "status": "ready",
        "config": {"thread_id": _SOUL_THREAD_ID, "ephemeral": False},
    })
    logger.info("Created SOUL RAG store: %s", store["id"])
    return store


async def _get_or_create_soul_document(store_id: str) -> dict[str, Any]:
    """Return the dedicated SOUL document row, creating it if missing."""
    from app.dal.database import db_manager

    result = (
        db_manager.table("rag_documents")
        .select("*")
        .eq("rag_store_id", store_id)
        .eq("filename", _SOUL_DOC_FILENAME)
        .limit(1)
        .execute()
    )
    if result.data:
        return result.data[0]

    doc = await rag_dal.create_document({
        "rag_store_id": store_id,
        "filename": _SOUL_DOC_FILENAME,
        "file_type": "text/markdown",
        "file_size": 0,
        "status": "processed",
    })
    logger.info("Created SOUL RAG document: %s", doc["id"])
    return doc


async def rebuild_soul_embeddings() -> int:
    """Delete existing SOUL embeddings and re-embed from current settings.

    Called after any SOUL field is updated.  Returns the number of
    chunks stored, or 0 when the SOUL is empty or no embedding model
    is configured.
    """
    t_start = time.monotonic()

    embedding_model = await get_system_embedding_model_string()
    if not embedding_model:
        logger.warning("rebuild_soul_embeddings: no embedding model configured, skipping")
        return 0

    store = await _get_or_create_soul_store()
    store_id = str(store["id"])
    doc = await _get_or_create_soul_document(store_id)
    doc_id = str(doc["id"])

    deleted = await vector_dal.delete_embeddings_for_thread(_SOUL_THREAD_ID)
    logger.info("rebuild_soul_embeddings: deleted %d old SOUL embeddings", deleted)

    soul_markdown = (await get_soul_description()) or ""
    if not soul_markdown.strip():
        logger.info("rebuild_soul_embeddings: SOUL is empty, nothing to embed")
        return 0

    chunks = _chunk_soul_sections(soul_markdown)
    if not chunks:
        logger.info("rebuild_soul_embeddings: chunking produced no chunks")
        return 0

    inserted = await embed_and_store_chunks(
        chunks,
        store_id,
        doc_id,
        embedding_model=embedding_model,
        thread_id=_SOUL_THREAD_ID,
    )

    elapsed = time.monotonic() - t_start
    logger.info(
        "rebuild_soul_embeddings: stored %d chunks in %.2fs (model=%s)",
        inserted, elapsed, embedding_model,
    )
    return inserted


def _chunk_soul_sections(soul_markdown: str) -> list[dict[str, Any]]:
    """Chunk the full SOUL markdown with section-aware strategy.

    Each chunk's metadata records which SOUL section it originated from.
    """
    all_chunks: list[dict[str, Any]] = []
    global_idx = 0

    section_pattern = re.compile(
        r"^##\s+\d+\.\s+(.+)$", re.MULTILINE,
    )
    splits = section_pattern.split(soul_markdown)

    if len(splits) < 3:
        raw = chunk_text(
            soul_markdown,
            strategy="section",
            chunk_size=_CHUNK_SIZE,
            chunk_overlap=_CHUNK_OVERLAP,
        )
        for c in raw:
            c["index"] = global_idx
            c.setdefault("metadata", {})["soul_section"] = "full"
            global_idx += 1
        return raw

    heading_to_field = {v: k for k, v in SOUL_SECTIONS.items()}

    i = 1
    while i < len(splits):
        heading = splits[i].strip()
        body = splits[i + 1].strip() if i + 1 < len(splits) else ""
        i += 2

        if not body:
            continue

        section_text = f"## {heading}\n{body}"
        field_key = heading_to_field.get(heading, heading)

        raw = chunk_text(
            section_text,
            strategy="section",
            chunk_size=_CHUNK_SIZE,
            chunk_overlap=_CHUNK_OVERLAP,
        )
        for c in raw:
            c["index"] = global_idx
            meta = c.get("metadata", {})
            meta["soul_section"] = field_key
            meta["heading"] = heading
            c["metadata"] = meta
            global_idx += 1

        all_chunks.extend(raw)

    return all_chunks


# ═══════════════════════════════════════════════════════════════════════
# Run-time: intent mapping and retrieval
# ═══════════════════════════════════════════════════════════════════════

def generate_soul_queries(manifest: dict[str, Any]) -> list[str]:
    """Derive SOUL retrieval queries from the workflow manifest.

    Scans node prompt fields (role, task, context, description) for
    intent keywords and maps them to pre-defined query templates.
    No LLM call is made.
    """
    text_blob = _extract_manifest_text(manifest).lower()
    tokens = set(_WORD_RE.findall(text_blob))

    matched_queries: list[str] = []
    for keywords, query_template in _INTENT_MAP:
        if tokens & keywords:
            matched_queries.append(query_template)
        if len(matched_queries) >= _MAX_QUERIES:
            break

    if not matched_queries:
        matched_queries.append(_FALLBACK_QUERY)

    return matched_queries


def _extract_manifest_text(manifest: dict[str, Any]) -> str:
    """Concatenate all descriptive text from the manifest nodes."""
    parts: list[str] = []

    wf_name = str(manifest.get("name", "")).strip()
    wf_desc = str(manifest.get("description", "")).strip()
    if wf_name:
        parts.append(wf_name)
    if wf_desc:
        parts.append(wf_desc)

    for node in manifest.get("nodes", []):
        node_type = str(node.get("node_type", "")).strip()
        if node_type in {"start", "end"}:
            continue

        name = str(node.get("name", "")).strip()
        desc = str(node.get("description", "")).strip()
        if name:
            parts.append(name)
        if desc:
            parts.append(desc)

        config = node.get("config") or {}
        prompt = config.get("prompt") or {}
        for field in ("role", "task", "context", "constraints"):
            val = str(prompt.get(field, "")).strip()
            if val:
                parts.append(val)

    return " ".join(parts)


async def retrieve_soul_context(
    manifest: dict[str, Any],
    *,
    top_k: int = _DEFAULT_TOP_K,
) -> dict[str, str]:
    """Retrieve relevant SOUL chunks for the given workflow manifest.

    Returns a dict compatible with the old ``build_soul_context_payload``
    signature: ``{"soul_markdown": ..., "soul_summary": ...}``.
    Both are empty, and nothing is read, when ``use_soul`` is false in the ``state_config``.
    """
    if (manifest.get("state_config") or {}).get("use_soul") is False:
        return {"soul_markdown": "", "soul_summary": ""}
    tracer = _get_tracer()
    span_ctx = (
        tracer.start_as_current_span(
            "soul-rag-retrieve",
            attributes={
                "openinference.span.kind": "RETRIEVER",
                "soul_rag.workflow_name": manifest.get("name", ""),
                "soul_rag.top_k": top_k,
            },
        )
        if tracer
        else _noop_span()
    )

    with span_ctx as span:
        return await _retrieve_soul_context_inner(manifest, top_k=top_k, span=span)


async def _retrieve_soul_context_inner(
    manifest: dict[str, Any],
    *,
    top_k: int = _DEFAULT_TOP_K,
    span: Any = None,
) -> dict[str, str]:
    t_start = time.monotonic()

    try:
        soul_markdown = (await get_soul_description() or "").strip()
    except Exception as exc:
        logger.warning("retrieve_soul_context: the SOUL could not be read: %s", type(exc).__name__)
        return {"soul_markdown": "", "soul_summary": ""}
    if len(soul_markdown) <= WHOLE_UP_TO:
        if span:
            span.set_attribute("soul_rag.whole", True)
            span.set_attribute("soul_rag.summary_chars", len(soul_markdown))
        # A section of the part of the prompt that it stands in, not a part of its own.
        return {"soul_markdown": soul_markdown, "soul_summary": re.sub(r"^## \d+\. ", "### ", soul_markdown, flags=re.MULTILINE)}

    embedding_model = await get_system_embedding_model_string()
    if not embedding_model:
        logger.info("retrieve_soul_context: no embedding model, returning empty")
        return {"soul_markdown": "", "soul_summary": ""}

    try:
        store = await _get_or_create_soul_store()
        store_id = str(store["id"])
    except Exception as exc:
        logger.warning("retrieve_soul_context: failed to resolve SOUL store: %s", type(exc).__name__)
        return {"soul_markdown": "", "soul_summary": ""}

    queries = generate_soul_queries(manifest)
    if span:
        span.set_attribute("soul_rag.queries", queries)
        span.set_attribute("soul_rag.query_count", len(queries))
        span.set_attribute("soul_rag.embedding_model", embedding_model)
    logger.info(
        "retrieve_soul_context: %d queries derived from manifest '%s'",
        len(queries), manifest.get("name", ""),
    )

    try:
        embed_start = time.monotonic()
        embeddings = await generate_embeddings(
            queries, embedding_model=embedding_model,
        )
        if span:
            span.set_attribute("soul_rag.embedding_ms", round((time.monotonic() - embed_start) * 1000))
    except Exception as exc:
        logger.warning("retrieve_soul_context: embedding generation failed: %s", type(exc).__name__)
        return {"soul_markdown": "", "soul_summary": ""}

    search_start = time.monotonic()
    search_tasks = [
        vector_dal.similarity_search(
            store_id,
            emb,
            top_k=top_k,
            thread_id=_SOUL_THREAD_ID,
        )
        for emb in embeddings
    ]
    results_per_query = await asyncio.gather(*search_tasks, return_exceptions=True)
    if span:
        span.set_attribute("soul_rag.search_ms", round((time.monotonic() - search_start) * 1000))

    seen_texts: set[str] = set()
    unique_chunks: list[dict[str, Any]] = []
    for result in results_per_query:
        if isinstance(result, Exception):
            logger.warning("retrieve_soul_context: search error: %s", type(result).__name__)
            continue
        for chunk in result:
            text = chunk.get("chunk_text", "")
            if text and text not in seen_texts:
                seen_texts.add(text)
                unique_chunks.append(chunk)

    unique_chunks = unique_chunks[:top_k]

    if not unique_chunks:
        logger.info("retrieve_soul_context: no matching SOUL chunks found")
        if span:
            span.set_attribute("soul_rag.chunks_returned", 0)
        return {"soul_markdown": "", "soul_summary": ""}

    soul_summary = _format_chunks_as_context(unique_chunks)
    elapsed = time.monotonic() - t_start

    if span:
        span.set_attribute("soul_rag.chunks_returned", len(unique_chunks))
        span.set_attribute("soul_rag.total_ms", round(elapsed * 1000))
        span.set_attribute("soul_rag.summary_chars", len(soul_summary))

    logger.info(
        "retrieve_soul_context: returning %d chunks (%.2fs)",
        len(unique_chunks), elapsed,
    )

    return {"soul_markdown": soul_markdown, "soul_summary": soul_summary}


def _format_chunks_as_context(chunks: list[dict[str, Any]]) -> str:
    """Format retrieved chunks into a markdown string for prompt injection."""
    parts: list[str] = []
    for chunk in chunks:
        text = chunk.get("chunk_text", "").strip()
        if text:
            parts.append(f"- {text}")
    return "\n".join(parts)
