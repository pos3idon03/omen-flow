"""Embedding generation for RAG chunks.

Uses LiteLLM's aembedding() for multi-provider support (OpenAI, Gemini,
Cohere, Bedrock, etc.) and stores results via the vector DAL.

Rate-limit resilience is provided via tenacity retry with exponential
backoff and inter-batch throttling.

Connection details (api_base, api_key) are resolved dynamically from
the llm_configs table so that self-hosted (Ollama) or remote providers
work without hard-coded env-var URLs.
"""

import asyncio
import math
import os
import time
from typing import Any

from litellm import aembedding
from litellm.exceptions import RateLimitError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.dal import vector_dal
from app.utils.logger import get_logger
from app.utils.model_calls import Caller, calls_of, counted_answer

logger = get_logger(__name__)

_BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "10"))
_INTER_BATCH_DELAY_S = 1.0




async def resolve_model_connection(model_string: str) -> dict[str, Any]:
    """Look up connection kwargs for *model_string* from llm_configs.

    The returned dict contains only the keys that have non-empty values
    so it can be unpacked directly into litellm calls::

        kwargs = await resolve_model_connection("ollama/embeddinggemma:latest")
        await aembedding(model=model, input=texts, **kwargs)

    All vendors (including Vertex AI) use ``api_key`` and ``api_base``
    forwarded as-is.
    """
    from app.dal import llm_dal
    from app.features.workflow.llm_provider import check_model_address, key_for

    if "/" in model_string:
        vendor, name = model_string.split("/", 1)
    else:
        vendor, name = "", model_string

    row = await llm_dal.get_llm_config_by_model(vendor, name)
    if not row:
        row = await llm_dal.get_llm_config_by_model(vendor, model_string)

    kwargs: dict[str, Any] = {}
    if row:
        if row.get("base_url"):
            check_model_address(model_string, row["base_url"])
            kwargs["api_base"] = row["base_url"].rstrip("/")

        if api_key := key_for(row.get("base_url"), row.get("api_key")):
            kwargs["api_key"] = api_key

    if kwargs:
        logger.debug(
            "resolve_model_connection(%s): api_base=%s, has_credential=%s",
            model_string,
            kwargs.get("api_base", "<default>"),
            bool(row and row.get("api_key")),
        )
    return kwargs


@retry(
    retry=retry_if_exception_type(RateLimitError),
    wait=wait_exponential(multiplier=2, min=2, max=60),
    stop=stop_after_attempt(5),
    reraise=True,
)
async def _embed_batch(
    model: str,
    texts: list[str],
    *,
    connection_kwargs: dict[str, Any] | None = None,
):
    """Single embedding API call wrapped with exponential-backoff retry."""
    with calls_of(Caller("embeddings")):  # in a run too: it would look as if the agent used this model
        return await counted_answer(model, aembedding(model=model, input=texts, **(connection_kwargs or {})))


async def generate_embeddings(
    texts: list[str],
    *,
    embedding_model: str,
) -> list[list[float]]:
    """Generate embeddings for a list of text chunks with throttling."""
    model = embedding_model
    conn_kwargs = await resolve_model_connection(model)
    total_batches = math.ceil(len(texts) / _BATCH_SIZE) if texts else 0
    logger.info(
        "Generating embeddings: %d texts, model=%s, api_base=%s, batch_size=%d (%d batches)",
        len(texts), model, conn_kwargs.get("api_base", "<default>"),
        _BATCH_SIZE, total_batches,
    )

    t_start = time.monotonic()
    embeddings: list[list[float]] = []
    for i in range(0, len(texts), _BATCH_SIZE):
        batch_num = i // _BATCH_SIZE + 1
        batch = texts[i: i + _BATCH_SIZE]
        response = await _embed_batch(model, batch, connection_kwargs=conn_kwargs)
        batch_embeddings = [item["embedding"] for item in response.data]
        embeddings.extend(batch_embeddings)
        logger.info(
            "Embedding batch %d/%d complete (%d texts)", batch_num, total_batches, len(batch),
        )
        if i + _BATCH_SIZE < len(texts):
            await asyncio.sleep(_INTER_BATCH_DELAY_S)

    elapsed = time.monotonic() - t_start
    dim = len(embeddings[0]) if embeddings else 0
    logger.info(
        "Generated %d embeddings (model=%s, dim=%d) in %.2fs",
        len(embeddings), model, dim, elapsed,
    )
    return embeddings


async def embed_and_store_chunks(
    chunks: list[dict[str, Any]],
    store_id: str,
    document_id: str,
    *,
    embedding_model: str,
    thread_id: str | None = None,
) -> int:
    """Generate embeddings for chunks and persist them."""
    if not chunks:
        logger.info("embed_and_store_chunks: no chunks to embed (store=%s, doc=%s)", store_id, document_id)
        return 0

    logger.info(
        "embed_and_store_chunks: %d chunks for store=%s, doc=%s, thread=%s",
        len(chunks), store_id, document_id, thread_id,
    )
    t_start = time.monotonic()

    texts = [c["text"] for c in chunks]
    embeddings = await generate_embeddings(texts, embedding_model=embedding_model)

    rows: list[dict[str, Any]] = []
    for chunk, embedding in zip(chunks, embeddings):
        row: dict[str, Any] = {
            "rag_store_id": store_id,
            "document_id": document_id,
            "chunk_text": chunk["text"],
            "chunk_index": chunk.get("index", 0),
            "embedding": embedding,
            "metadata": chunk.get("metadata", {}),
        }
        if thread_id:
            row["thread_id"] = thread_id
        rows.append(row)

    inserted = await vector_dal.insert_embeddings(rows)
    elapsed = time.monotonic() - t_start
    logger.info(
        "embed_and_store_chunks complete: %d stored (store=%s, doc=%s, thread=%s) in %.2fs",
        inserted, store_id, document_id, thread_id, elapsed,
    )
    return inserted


async def get_query_embedding(
    query: str,
    *,
    embedding_model: str,
) -> list[float]:
    """Generate an embedding for a single query string."""
    model = embedding_model
    conn_kwargs = await resolve_model_connection(model)
    t_start = time.monotonic()
    response = await _embed_batch(model, [query], connection_kwargs=conn_kwargs)
    embedding = response.data[0]["embedding"]
    elapsed = time.monotonic() - t_start
    logger.info(
        "Query embedding: model=%s, api_base=%s, query_len=%d, dim=%d in %.2fs",
        model, conn_kwargs.get("api_base", "<default>"),
        len(query), len(embedding), elapsed,
    )
    return embedding
