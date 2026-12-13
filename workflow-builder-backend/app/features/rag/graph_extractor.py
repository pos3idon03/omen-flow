"""Graph extraction using LlamaIndex PropertyGraphIndex.

Extracts entity-relationship triples from document chunks and stores
them in Neo4j via the neo4j_dal.  Chunks are processed in batches so
that a cancellation signal is checked between batches, allowing the
extraction to be interrupted promptly.

Cancellation can be provided either as a ``threading.Event`` (legacy
in-process path) or as an async callable returning bool (arq worker
path using Redis keys).

Resilience: each LLM call carries a per-call timeout, each batch is
wrapped with a per-batch timeout, and individual batches that fail
repeatedly are skipped so that a single bad chunk cannot stall the
entire extraction.
"""

import asyncio
import functools
import inspect
import os
import threading
import time
from typing import Any, Callable, Coroutine, Union

from app.dal import neo4j_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_BATCH_SIZE = 10

_LLM_CALL_TIMEOUT = int(os.getenv("GRAPH_LLM_CALL_TIMEOUT", "180"))
_LLM_MAX_RETRIES = int(os.getenv("GRAPH_LLM_MAX_RETRIES", "2"))
_BATCH_TIMEOUT = int(os.getenv("GRAPH_BATCH_TIMEOUT", "900"))
_BATCH_MAX_RETRIES = int(os.getenv("GRAPH_BATCH_MAX_RETRIES", "2"))
_HEALTH_CHECK_TIMEOUT = int(os.getenv("GRAPH_HEALTH_CHECK_TIMEOUT", "15"))

_OLLAMA_NUM_WORKERS = int(os.getenv("GRAPH_OLLAMA_NUM_WORKERS", "2"))
_DEFAULT_NUM_WORKERS = int(os.getenv("GRAPH_NUM_WORKERS", "4"))

CancelSignal = Union[threading.Event, Callable[[], Coroutine[Any, Any, bool]], None]
ProgressCallback = Union[
    Callable[[int, int, int], Any],
    Callable[[int, int, int], Coroutine[Any, Any, Any]],
    None,
]


def _is_ollama_model(model: str) -> bool:
    """Return True when *model* targets a local Ollama instance."""
    return "ollama" in model.lower()


def _resolve_num_workers(model: str) -> int:
    """Pick concurrency for SchemaLLMPathExtractor based on the provider.

    Local Ollama can only serve a limited number of concurrent inference
    requests before they queue and timeout, so we default to a lower
    value for Ollama models.
    """
    if _is_ollama_model(model):
        return _OLLAMA_NUM_WORKERS
    return _DEFAULT_NUM_WORKERS


async def extract_graph_from_chunks(
    chunks: list[dict[str, Any]],
    *,
    entity_types: list[str] | None = None,
    relationship_types: list[str] | None = None,
    llm_model: str = "gpt-4o",
    embedding_model: str | None = None,
    database: str = "neo4j",
    store_id: str = "",
    progress_callback: ProgressCallback = None,
    cancel_event: threading.Event | None = None,
    cancel_check: Callable[[], Coroutine[Any, Any, bool]] | None = None,
    batch_size: int = _DEFAULT_BATCH_SIZE,
) -> int:
    """Run LlamaIndex graph extraction on text chunks and store triples.

    Chunks are processed in batches of *batch_size* so that cancellation
    is respected between batches.  Returns the total number of triples
    inserted.

    *cancel_event*  — legacy ``threading.Event`` (set = cancelled).
    *cancel_check*  — async callable returning ``True`` when cancelled
                      (preferred for the arq worker path).
    *progress_callback* — called after each batch with
                          ``(batch_idx, total_batches, running_triple_count)``.
                          May be sync or async.
    """
    from llama_index.core import Document, PropertyGraphIndex, Settings
    from llama_index.core.indices.property_graph import SchemaLLMPathExtractor
    from llama_index.graph_stores.neo4j import Neo4jPropertyGraphStore

    entity_types = entity_types or ["Person", "Organization", "Location", "Event", "Concept"]
    relationship_types = relationship_types or [
        "WORKS_AT", "LOCATED_IN", "RELATED_TO", "PART_OF",
        "CAUSES", "INVESTED_IN", "FOUNDED", "MANAGES",
    ]

    neo4j_uri = os.getenv("NEO4J_URI", "bolt://neo4j:7687")
    neo4j_user = os.getenv("NEO4J_USER", "neo4j")
    neo4j_password = os.getenv("NEO4J_PASSWORD", "changeme")

    logger.info("Connecting to Neo4j: uri=%s, database=%s", neo4j_uri, database)

    graph_store = Neo4jPropertyGraphStore(
        username=neo4j_user,
        password=neo4j_password,
        url=neo4j_uri,
        database=database,
    )

    llm_conn = await _resolve_model_connection(llm_model)
    embed_conn = await _resolve_model_connection(embedding_model) if embedding_model else {}
    logger.info(
        "LLM config: model=%s, api_base=%s, embedding_model=%s, embed_api_base=%s",
        llm_model, llm_conn.get("api_base", "<default>"),
        embedding_model or "default", embed_conn.get("api_base", "<default>"),
    )

    llm, embed_model = _configure_llm(
        llm_model,
        embedding_model=embedding_model,
        llm_connection=llm_conn,
        embed_connection=embed_conn,
    )

    logger.info(
        "Timeout config: per_call=%ds, max_retries=%d, batch_timeout=%ds",
        _LLM_CALL_TIMEOUT, _LLM_MAX_RETRIES, _BATCH_TIMEOUT,
    )

    await _preflight_llm_check(llm_model, llm_conn)

    documents = [
        Document(text=c["text"], metadata={"chunk_index": c.get("index", 0)})
        for c in chunks
        if c.get("text", "").strip()
    ]

    if not documents:
        logger.warning("No documents to extract from")
        return 0

    num_workers = _resolve_num_workers(llm_model)
    kg_extractor = SchemaLLMPathExtractor(
        llm=llm,
        possible_entities=entity_types,
        possible_relations=relationship_types,
        strict=False,
        num_workers=num_workers,
    )

    logger.info(
        "Starting graph extraction: %d documents (from %d chunks), "
        "entities=%s, relations=%s, batch_size=%d, num_workers=%d",
        len(documents), len(chunks),
        entity_types, relationship_types, batch_size, num_workers,
    )

    await _check_cancelled(cancel_event, cancel_check, store_id, "before start")

    total_chars = sum(len(d.text) for d in documents)
    logger.info(
        "Total input size: %d documents, %d chars (~%d tokens est.)",
        len(documents), total_chars, total_chars // 4,
    )

    t_start = time.monotonic()
    batches = _split_into_batches(documents, batch_size)
    total_batches = len(batches)
    prev_triple_count = 0
    batch_durations: list[float] = []
    skipped_batches: list[int] = []

    for batch_idx, batch in enumerate(batches, 1):
        await _check_cancelled(
            cancel_event, cancel_check, store_id,
            f"before batch {batch_idx}/{total_batches}",
        )

        batch_chars = sum(len(d.text) for d in batch)
        batch_t = time.monotonic()
        logger.info(
            "Processing batch %d/%d (%d chunks, %d chars, ~%d LLM calls) for store %s",
            batch_idx, total_batches, len(batch), batch_chars, len(batch),
            store_id,
        )

        build_fn = functools.partial(
            PropertyGraphIndex.from_documents,
            batch,
            property_graph_store=graph_store,
            kg_extractors=[kg_extractor],
            show_progress=True,
        )

        batch_succeeded = False
        for attempt in range(1, _BATCH_MAX_RETRIES + 1):
            try:
                await _run_with_cancel_monitor(
                    build_fn, cancel_event, cancel_check, store_id,
                    label=f"batch {batch_idx}/{total_batches} (attempt {attempt})",
                    batch_timeout=_BATCH_TIMEOUT,
                )
                batch_succeeded = True
                break
            except asyncio.CancelledError:
                elapsed = time.monotonic() - t_start
                logger.info(
                    "Graph extraction cancelled during batch %d after %.2fs for store %s",
                    batch_idx, elapsed, store_id,
                )
                raise
            except asyncio.TimeoutError:
                logger.warning(
                    "Batch %d/%d attempt %d/%d timed out after %ds for store %s",
                    batch_idx, total_batches, attempt, _BATCH_MAX_RETRIES,
                    _BATCH_TIMEOUT, store_id,
                )
            except Exception as e:
                is_cancelled = _is_event_cancelled(cancel_event)
                if not is_cancelled and cancel_check:
                    is_cancelled = await cancel_check()
                if is_cancelled:
                    elapsed = time.monotonic() - t_start
                    logger.info(
                        "Graph extraction cancelled during batch %d after %.2fs for store %s",
                        batch_idx, elapsed, store_id,
                    )
                    raise asyncio.CancelledError()
                logger.warning(
                    "Batch %d/%d attempt %d/%d failed: %s",
                    batch_idx, total_batches, attempt, _BATCH_MAX_RETRIES, type(e).__name__,
                )

        if not batch_succeeded:
            skipped_batches.append(batch_idx)
            logger.error(
                "Batch %d/%d SKIPPED after %d failed attempts for store %s "
                "(%d chunks lost). Continuing with remaining batches.",
                batch_idx, total_batches, _BATCH_MAX_RETRIES, store_id, len(batch),
            )
            continue

        batch_elapsed = time.monotonic() - batch_t
        batch_durations.append(batch_elapsed)
        running_count = await neo4j_dal.get_triple_count(database=database)
        new_triples = running_count - prev_triple_count
        prev_triple_count = running_count

        avg_batch_time = sum(batch_durations) / len(batch_durations)
        remaining_batches = total_batches - batch_idx
        eta_seconds = avg_batch_time * remaining_batches
        overall_elapsed = time.monotonic() - t_start
        overall_pct = (batch_idx / total_batches) * 100

        logger.info(
            "Batch %d/%d complete in %.1fs — +%d triples (total: %d) | "
            "%.1f%% done | elapsed: %.1fs | ETA: %.1fs (~%.0fm) | avg batch: %.1fs",
            batch_idx, total_batches, batch_elapsed,
            new_triples, running_count,
            overall_pct, overall_elapsed, eta_seconds, eta_seconds / 60,
            avg_batch_time,
        )

        if progress_callback:
            result = progress_callback(batch_idx, total_batches, running_count)
            if inspect.isawaitable(result):
                await result

    if skipped_batches:
        logger.warning(
            "Graph extraction finished with %d/%d batches skipped: %s",
            len(skipped_batches), total_batches, skipped_batches,
        )

    index_elapsed = time.monotonic() - t_start
    raw_count = await neo4j_dal.get_triple_count(database=database)
    logger.info(
        "Graph extraction complete: %d triples in %.1fs (%.1f triples/s, "
        "%d batches, avg %.1fs/batch, tagging deferred to caller)",
        raw_count, index_elapsed,
        raw_count / index_elapsed if index_elapsed > 0 else 0,
        total_batches,
        index_elapsed / total_batches if total_batches > 0 else 0,
    )

    return raw_count


_CANCEL_POLL_INTERVAL = 5  # seconds between cancellation checks during a batch


async def _run_with_cancel_monitor(
    build_fn: Any,
    cancel_event: threading.Event | None,
    cancel_check: Callable[[], Coroutine[Any, Any, bool]] | None,
    store_id: str,
    *,
    label: str = "",
    poll_interval: float = _CANCEL_POLL_INTERVAL,
    batch_timeout: int | None = None,
) -> None:
    """Run *build_fn* in a thread while polling for cancellation.

    If cancellation is detected mid-batch, the await returns immediately
    with ``CancelledError``.  The orphaned thread will finish on its own
    but the extraction loop stops without waiting 8+ minutes per batch.

    *batch_timeout* (seconds) caps the wall-clock time for the entire
    batch.  If exceeded, ``asyncio.TimeoutError`` is raised so the
    caller can retry or skip.
    """

    async def _poll_cancel() -> None:
        while True:
            await asyncio.sleep(poll_interval)
            if _is_event_cancelled(cancel_event):
                logger.info("Cancel detected by monitor during %s for store %s", label, store_id)
                return
            if cancel_check and await cancel_check():
                logger.info("Cancel detected by monitor during %s for store %s", label, store_id)
                return

    build_task = asyncio.ensure_future(asyncio.to_thread(build_fn))
    cancel_task = asyncio.ensure_future(_poll_cancel())

    effective_timeout = batch_timeout or _BATCH_TIMEOUT

    try:
        done, pending = await asyncio.wait(
            {build_task, cancel_task},
            return_when=asyncio.FIRST_COMPLETED,
            timeout=effective_timeout,
        )
    except asyncio.CancelledError:
        build_task.cancel()
        cancel_task.cancel()
        raise

    if not done:
        build_task.cancel()
        cancel_task.cancel()
        logger.error(
            "Batch timeout (%ds) exceeded during %s for store %s",
            effective_timeout, label, store_id,
        )
        raise asyncio.TimeoutError(
            f"Batch {label} exceeded {effective_timeout}s timeout"
        )

    if cancel_task in done:
        build_task.cancel()
        raise asyncio.CancelledError()

    cancel_task.cancel()
    build_task.result()


def _is_event_cancelled(cancel_event: threading.Event | None) -> bool:
    return bool(cancel_event and cancel_event.is_set())


async def _check_cancelled(
    cancel_event: threading.Event | None,
    cancel_check: Callable[[], Coroutine[Any, Any, bool]] | None,
    store_id: str,
    label: str,
) -> None:
    """Raise ``CancelledError`` if any cancel signal is active."""
    if _is_event_cancelled(cancel_event):
        logger.info("Graph extraction cancelled %s for store %s", label, store_id)
        raise asyncio.CancelledError()
    if cancel_check and await cancel_check():
        logger.info("Graph extraction cancelled %s for store %s", label, store_id)
        raise asyncio.CancelledError()


def _split_into_batches(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


async def extract_graph_manual(
    chunks: list[dict[str, Any]],
    *,
    entity_types: list[str] | None = None,
    relationship_types: list[str] | None = None,
    llm_model: str = "gpt-4o",
    database: str = "neo4j",
) -> int:
    """Fallback extraction using direct LLM calls and neo4j_dal for storage.

    Useful when the full LlamaIndex pipeline is not available.
    """
    from litellm import acompletion
    import json

    entity_types = entity_types or ["Person", "Organization", "Location"]
    relationship_types = relationship_types or ["RELATED_TO", "WORKS_AT", "LOCATED_IN"]

    logger.info(
        "Manual graph extraction: %d chunks, model=%s, database=%s, "
        "entities=%s, relations=%s",
        len(chunks), llm_model, database, entity_types, relationship_types,
    )

    t_start = time.monotonic()
    total_triples = 0
    processed = 0
    failed = 0
    for idx, chunk in enumerate(chunks, 1):
        text = chunk.get("text", "")
        if not text.strip():
            continue

        prompt = (
            f"Extract entity-relationship triples from the following text.\n"
            f"Entity types: {', '.join(entity_types)}\n"
            f"Relationship types: {', '.join(relationship_types)}\n\n"
            f"Text: {text}\n\n"
            f"Return a JSON array of objects with keys: "
            f"subject, subject_type, predicate, object, object_type.\n"
            f"Return ONLY valid JSON, no other text."
        )

        try:
            response = await acompletion(
                model=llm_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
            )
            content = response.choices[0].message.content.strip()
            if content.startswith("```"):
                content = content.split("\n", 1)[-1].rsplit("```", 1)[0]
            triples = json.loads(content)
            if isinstance(triples, list):
                count = await neo4j_dal.insert_triples(triples, database=database)
                total_triples += count
                processed += 1
                logger.info(
                    "Manual extraction chunk %d/%d: %d triples extracted",
                    idx, len(chunks), count,
                )
            else:
                logger.warning(
                    "Manual extraction chunk %d/%d: LLM returned non-list type %s",
                    idx, len(chunks), type(triples).__name__,
                )
        except Exception as e:
            failed += 1
            logger.warning(
                "Failed to extract triples from chunk %d/%d: %s", idx, len(chunks), type(e).__name__,
            )
            continue

    elapsed = time.monotonic() - t_start
    logger.info(
        "Manual graph extraction complete: %d total triples from %d/%d chunks "
        "(%d failed) in %.2fs",
        total_triples, processed, len(chunks), failed, elapsed,
    )
    return total_triples


async def _preflight_llm_check(
    model: str,
    connection: dict[str, Any],
) -> None:
    """Verify the LLM provider is reachable before starting extraction.

    Sends a trivial completion request with a short timeout.  Raises on
    failure so the extraction task can report a clear error instead of
    silently timing out deep into the batch loop.
    """
    import httpx

    api_base = connection.get("api_base", "")
    if not api_base:
        logger.info("Preflight check: no explicit api_base; skipping connectivity probe")
        return

    probe_url = api_base.rstrip("/")
    if "ollama" in model.lower() or "ollama" in api_base.lower() or ":11434" in api_base:
        probe_url = f"{probe_url.rsplit('/api', 1)[0]}/api/tags"

    logger.info("Preflight LLM health check: %s (timeout=%ds)", probe_url, _HEALTH_CHECK_TIMEOUT)
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_CHECK_TIMEOUT) as client:
            resp = await client.get(probe_url)
            resp.raise_for_status()
        logger.info("Preflight check passed: %s -> %d", probe_url, resp.status_code)
    except Exception as exc:
        logger.error(
            "Preflight LLM health check FAILED: %s — %s. "
            "The LLM provider may be unreachable. Aborting extraction.",
            probe_url, type(exc).__name__,
        )
        raise ConnectionError(
            f"LLM provider unreachable at {probe_url}: {exc}"
        ) from exc


async def _resolve_model_connection(model_string: str) -> dict[str, Any]:
    """Look up api_base and api_key for a model from the llm_configs table."""
    from app.features.rag.embedding_manager import resolve_model_connection
    return await resolve_model_connection(model_string)


_EMBED_BATCH_SIZE = 50


def _rewrite_vertex_model_with_key(model: str, api_key: str | None) -> str:
    """Switch ``vertex_ai/`` to ``gemini/`` when an API key is available.

    ``vertex_ai/`` tells LiteLLM to authenticate via GCP ADC which fails
    in containers without mounted credentials.  ``gemini/`` routes through
    Google AI Studio's Generative Language API which accepts API keys.
    """
    if api_key and model.lower().startswith("vertex_ai/"):
        return "gemini/" + model.split("/", 1)[1]
    return model


def _configure_llm(
    model_name: str,
    *,
    embedding_model: str | None = None,
    llm_connection: dict[str, Any] | None = None,
    embed_connection: dict[str, Any] | None = None,
):
    """Configure LlamaIndex's global LLM and embedding settings.

    Returns (llm, embed_model) for callers that need explicit references.
    """
    from llama_index.core import Settings
    from llama_index.core.types import PydanticProgramMode
    from llama_index.llms.litellm import LiteLLM

    llm_kwargs: dict[str, Any] = {}
    conn = llm_connection or {}
    for key in ("api_key", "api_base"):
        if conn.get(key):
            llm_kwargs[key] = conn[key]

    resolved_model = _rewrite_vertex_model_with_key(
        model_name, conn.get("api_key"),
    )

    additional: dict[str, Any] = {
        "timeout": _LLM_CALL_TIMEOUT,
    }

    llm = LiteLLM(
        model=resolved_model,
        temperature=0.0,
        pydantic_program_mode=PydanticProgramMode.LLM,
        additional_kwargs=additional,
        max_retries=_LLM_MAX_RETRIES,
        **llm_kwargs,
    )
    embed_model = _build_embed_model(embedding_model, connection=embed_connection)
    Settings.llm = llm
    Settings.embed_model = embed_model
    Settings.embed_batch_size = _EMBED_BATCH_SIZE
    return llm, embed_model


def _build_embed_model(
    embedding_model: str | None = None,
    *,
    connection: dict[str, Any] | None = None,
):
    """Build a LlamaIndex-compatible embedding model backed by LiteLLM.

    *connection* carries ``api_base`` / ``api_key`` resolved from the
    llm_configs table so that self-hosted or remote providers are reached
    without hard-coded env vars.
    """
    from llama_index.core.embeddings import BaseEmbedding
    from pydantic import Field as PydanticField
    import litellm
    from litellm.exceptions import RateLimitError
    from tenacity import (
        retry,
        retry_if_exception_type,
        stop_after_attempt,
        wait_exponential,
    )
    resolved = embedding_model
    conn = connection or {}

    _retry_sync = retry(
        retry=retry_if_exception_type(RateLimitError),
        wait=wait_exponential(multiplier=2, min=2, max=60),
        stop=stop_after_attempt(5),
        reraise=True,
    )
    _retry_async = retry(
        retry=retry_if_exception_type(RateLimitError),
        wait=wait_exponential(multiplier=2, min=2, max=60),
        stop=stop_after_attempt(5),
        reraise=True,
    )

    class _LiteLLMEmbedding(BaseEmbedding):
        model_name: str = PydanticField(default=resolved)
        _conn_kwargs: dict[str, Any] = conn

        @_retry_sync
        def _get_text_embedding(self, text: str) -> list[float]:
            resp = litellm.embedding(
                model=self.model_name, input=[text], **self._conn_kwargs,
            )
            return resp.data[0]["embedding"]

        def _get_text_embeddings(self, texts: list[str]) -> list[list[float]]:
            """Batch multiple texts in a single API call."""
            kw = self._conn_kwargs

            @_retry_sync
            def _call(batch: list[str]):
                return litellm.embedding(model=self.model_name, input=batch, **kw)

            resp = _call(texts)
            return [item["embedding"] for item in resp.data]

        def _get_query_embedding(self, query: str) -> list[float]:
            return self._get_text_embedding(query)

        @_retry_async
        async def _aget_text_embedding(self, text: str) -> list[float]:
            resp = await litellm.aembedding(
                model=self.model_name, input=[text], **self._conn_kwargs,
            )
            return resp.data[0]["embedding"]

        async def _aget_query_embedding(self, query: str) -> list[float]:
            return await self._aget_text_embedding(query)

    return _LiteLLMEmbedding(model_name=resolved)
