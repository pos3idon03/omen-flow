"""RAG evaluation pipeline with retrieval metrics, RAGAS scoring, and citation analysis.

Compares GraphRAG (graph + vector) answers against vector-only answers
using golden question/answer pairs.  Computes retrieval-level metrics
(Recall@k, MRR, nDCG) and generation-level metrics (faithfulness,
answer relevancy, context precision/recall, citation correctness).
"""

import re
import time
from typing import Any

from litellm import acompletion

from app.features.rag.citation_scorer import score_citation_correctness
from app.features.rag.embedding_manager import resolve_model_connection
from app.features.rag.model_resolver import resolve_rag_llm_model
from app.features.rag.rag_query import hybrid_search, vector_only_search
from app.features.rag.ragas_scorer import score_batch as ragas_score_batch
from app.features.rag.retrieval_metrics import (
    build_retrieved_artifacts,
    compute_retrieval_metrics,
    extract_chunk_ids,
)
from app.features.settings.settings_manager import get_system_llm_model_string
from app.utils.logger import get_logger
from app.utils.model_calls import counted_answer, counted_as

logger = get_logger(__name__)

_MAX_CONTEXT_CHARS = 100_000
_FLOAT_RE = re.compile(r"(?<!\d)(0(?:\.\d+)?|1(?:\.0+)?)(?!\d)")


def _extract_score(text: str) -> float | None:
    """Extract a 0.0–1.0 score from LLM output that may contain prose.

    Handles responses like ``"0.85"``, ``"Score: 0.9"``,
    ``"The faithfulness is 0.75 because…"``, etc.
    """
    text = text.strip()
    try:
        val = float(text)
        if 0.0 <= val <= 1.0:
            return val
    except ValueError:
        pass

    matches = _FLOAT_RE.findall(text)
    for m in matches:
        val = float(m)
        if 0.0 <= val <= 1.0:
            return val
    return None


def _safe_avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


@counted_as("knowledge_evaluation")
async def evaluate_rag(
    store_id: str,
    questions: list[dict[str, Any]],
    *,
    database: str = "neo4j",
    llm_model: str | None = None,
    embedding_model: str,
    evaluator_model: str | None = None,
    use_keyword: bool = False,
    use_multi_query: bool = False,
    multi_query_count: int = 3,
    multi_query_llm_model: str | None = None,
    use_reranking: bool = False,
    rerank_llm_model: str | None = None,
    rrf_constant: int = 60,
    top_k: int = 5,
) -> dict[str, Any]:
    """Run evaluation on a set of golden Q&A pairs.

    For each question, retrieves context via both GraphRAG and vector-only
    methods, generates answers with an LLM, and computes quality metrics
    at both the retrieval and generation levels.

    Model resolution follows the system settings priority chain:
    - ``llm_model``: store config -> system primary -> secondary -> tertiary
    - ``evaluator_model``: store config -> llm_model -> system settings
    """
    llm_model = await resolve_rag_llm_model(llm_model)
    judge_model = await resolve_rag_llm_model(evaluator_model or llm_model)

    llm_conn = await resolve_model_connection(llm_model)
    judge_conn = (
        await resolve_model_connection(judge_model)
        if judge_model != llm_model else llm_conn
    )

    logger.info(
        "evaluate_rag: llm=%s, judge=%s, %d questions",
        llm_model, judge_model, len(questions),
    )

    results: list[dict[str, Any]] = []
    total_graph_latency = 0.0
    total_vector_latency = 0.0
    total_graph_tokens = 0
    total_vector_tokens = 0

    graph_recalls: list[float] = []
    graph_mrrs: list[float] = []
    graph_ndcgs: list[float] = []
    vector_recalls: list[float] = []
    vector_mrrs: list[float] = []
    vector_ndcgs: list[float] = []

    for qa in questions:
        question = qa.get("question", "")
        expected = qa.get("expected_answer", "")
        relevant_ids: list[str] = qa.get("relevant_chunk_ids") or []
        if not question:
            continue

        # --- GraphRAG retrieval + answer ---
        t0 = time.time()
        graph_result = await hybrid_search(
            store_id, question,
            database=database,
            top_k=top_k,
            embedding_model=embedding_model,
            use_keyword=use_keyword,
            use_multi_query=use_multi_query,
            multi_query_count=multi_query_count,
            multi_query_llm_model=multi_query_llm_model,
            use_reranking=use_reranking,
            rerank_llm_model=rerank_llm_model,
            rrf_constant=rrf_constant,
            llm_model=llm_model,
        )
        graph_fused = graph_result.get("fused_results", [])
        graph_labeled_ctx, graph_cite_map = _build_eval_context(graph_fused)
        graph_answer, graph_tokens = await _generate_answer(
            question, graph_labeled_ctx, llm_model, connection_kwargs=llm_conn,
        )
        graph_latency = time.time() - t0

        # --- Vector-only retrieval + answer ---
        t0 = time.time()
        vector_result = await vector_only_search(
            store_id, question, top_k=top_k, embedding_model=embedding_model,
        )
        vector_chunks = vector_result.get("vector_context", [])
        vector_labeled_ctx, vector_cite_map = _build_eval_context(vector_chunks)
        vector_answer, vector_tokens = await _generate_answer(
            question, vector_labeled_ctx, llm_model, connection_kwargs=llm_conn,
        )
        vector_latency = time.time() - t0

        # --- Faithfulness scoring ---
        faithfulness_graph = await _score_faithfulness(
            question, graph_answer, graph_labeled_ctx, judge_model,
            connection_kwargs=judge_conn,
        )
        faithfulness_vector = await _score_faithfulness(
            question, vector_answer, vector_labeled_ctx, judge_model,
            connection_kwargs=judge_conn,
        )

        # --- Citation scoring ---
        graph_citation = await score_citation_correctness(
            graph_answer, graph_fused, citation_map=graph_cite_map,
            llm_model=judge_model, connection_kwargs=judge_conn,
        )
        vector_citation = await score_citation_correctness(
            vector_answer, vector_chunks, citation_map=vector_cite_map,
            llm_model=judge_model, connection_kwargs=judge_conn,
        )

        # --- Retrieval metrics (when relevant IDs are available) ---
        graph_retrieved_ids = extract_chunk_ids(graph_fused)
        vector_retrieved_ids = extract_chunk_ids(vector_chunks)

        graph_ret_metrics: dict[str, float] | None = None
        vector_ret_metrics: dict[str, float] | None = None

        if relevant_ids:
            graph_ret_metrics = compute_retrieval_metrics(
                graph_retrieved_ids, relevant_ids, k=top_k,
            )
            vector_ret_metrics = compute_retrieval_metrics(
                vector_retrieved_ids, relevant_ids, k=top_k,
            )
            graph_recalls.append(graph_ret_metrics["recall_at_k"])
            graph_mrrs.append(graph_ret_metrics["mrr"])
            graph_ndcgs.append(graph_ret_metrics["ndcg_at_k"])
            vector_recalls.append(vector_ret_metrics["recall_at_k"])
            vector_mrrs.append(vector_ret_metrics["mrr"])
            vector_ndcgs.append(vector_ret_metrics["ndcg_at_k"])

        # --- Chunk artifacts ---
        graph_artifacts = build_retrieved_artifacts(graph_fused)
        vector_artifacts = build_retrieved_artifacts(vector_chunks)

        total_graph_latency += graph_latency
        total_vector_latency += vector_latency
        total_graph_tokens += graph_tokens
        total_vector_tokens += vector_tokens

        results.append({
            "question": question,
            "expected_answer": expected,
            "graph_rag": {
                "answer": graph_answer,
                "faithfulness": faithfulness_graph,
                "latency_s": round(graph_latency, 2),
                "tokens": graph_tokens,
                "retrieved_chunks": graph_artifacts,
                "retrieval_metrics": graph_ret_metrics,
                "citation_precision": graph_citation["citation_precision"],
                "citation_recall": graph_citation["citation_recall"],
                "cited_chunk_ids": graph_citation["cited_chunk_ids"],
                "citation_map": graph_cite_map,
            },
            "vector_rag": {
                "answer": vector_answer,
                "faithfulness": faithfulness_vector,
                "latency_s": round(vector_latency, 2),
                "tokens": vector_tokens,
                "retrieved_chunks": vector_artifacts,
                "retrieval_metrics": vector_ret_metrics,
                "citation_precision": vector_citation["citation_precision"],
                "citation_recall": vector_citation["citation_recall"],
                "cited_chunk_ids": vector_citation["cited_chunk_ids"],
                "citation_map": vector_cite_map,
            },
        })

    # --- RAGAS batch scoring (best-effort) ---
    if results:
        graph_ragas = await ragas_score_batch(
            [r["question"] for r in results],
            [r["graph_rag"]["answer"] for r in results],
            [[c.get("chunk_text_preview", "") for c in r["graph_rag"]["retrieved_chunks"]] for r in results],
            [r["expected_answer"] for r in results],
            evaluator_model=judge_model,
            connection_kwargs=judge_conn,
        )
        vector_ragas = await ragas_score_batch(
            [r["question"] for r in results],
            [r["vector_rag"]["answer"] for r in results],
            [[c.get("chunk_text_preview", "") for c in r["vector_rag"]["retrieved_chunks"]] for r in results],
            [r["expected_answer"] for r in results],
            evaluator_model=judge_model,
            connection_kwargs=judge_conn,
        )
        for i, r in enumerate(results):
            if i < len(graph_ragas):
                r["graph_rag"]["ragas_metrics"] = graph_ragas[i]
            if i < len(vector_ragas):
                r["vector_rag"]["ragas_metrics"] = vector_ragas[i]

    n = len(results) or 1
    summary: dict[str, Any] = {
        "total_questions": len(results),
        "avg_graph_faithfulness": round(
            sum(r["graph_rag"]["faithfulness"] for r in results) / n, 3,
        ),
        "avg_vector_faithfulness": round(
            sum(r["vector_rag"]["faithfulness"] for r in results) / n, 3,
        ),
        "total_graph_latency_s": round(total_graph_latency, 2),
        "total_vector_latency_s": round(total_vector_latency, 2),
        "total_graph_tokens": total_graph_tokens,
        "total_vector_tokens": total_vector_tokens,
    }

    if graph_recalls:
        summary.update({
            "avg_graph_recall": _safe_avg(graph_recalls),
            "avg_graph_mrr": _safe_avg(graph_mrrs),
            "avg_graph_ndcg": _safe_avg(graph_ndcgs),
            "avg_vector_recall": _safe_avg(vector_recalls),
            "avg_vector_mrr": _safe_avg(vector_mrrs),
            "avg_vector_ndcg": _safe_avg(vector_ndcgs),
        })

    # Citation averages
    graph_cite_prec = [r["graph_rag"]["citation_precision"] for r in results]
    graph_cite_rec = [r["graph_rag"]["citation_recall"] for r in results]
    vector_cite_prec = [r["vector_rag"]["citation_precision"] for r in results]
    vector_cite_rec = [r["vector_rag"]["citation_recall"] for r in results]
    summary["avg_graph_citation_precision"] = _safe_avg(graph_cite_prec)
    summary["avg_graph_citation_recall"] = _safe_avg(graph_cite_rec)
    summary["avg_vector_citation_precision"] = _safe_avg(vector_cite_prec)
    summary["avg_vector_citation_recall"] = _safe_avg(vector_cite_rec)

    return {"results": results, "summary": summary}


def _build_citation_label(index: int, chunk: dict[str, Any]) -> str:
    """Build a human-readable citation label for a chunk.

    Examples:
        ``[1: IT_Policy.pdf, p.3]``
        ``[1: IT_Policy.pdf, pp.2-4]``
        ``[1: Chunk 5]``
    """
    metadata = chunk.get("metadata") or {}
    source = metadata.get("source", "")
    pages = metadata.get("pages", [])

    parts: list[str] = []
    if source:
        parts.append(source)
    if pages:
        if len(pages) == 1:
            parts.append(f"p.{pages[0]}")
        else:
            parts.append(f"pp.{pages[0]}-{pages[-1]}")

    if parts:
        label = ", ".join(parts)
    else:
        chunk_idx = chunk.get("chunk_index", index - 1)
        source_type = chunk.get("source_type", "")
        if source_type == "graph":
            label = "Knowledge Graph"
        else:
            label = f"Chunk {chunk_idx}"

    return f"[{index}: {label}]"


def _build_eval_context(
    chunks: list[dict[str, Any]],
) -> tuple[str, dict[int, dict[str, Any]]]:
    """Build labeled evaluation context from retrieved chunks.

    Each chunk gets a numbered label with available metadata (source
    filename, page numbers).  Returns ``(context_text, citation_map)``
    where *citation_map* maps the 1-based index to chunk metadata for
    the citation scorer.
    """
    if not chunks:
        return "", {}

    parts: list[str] = []
    citation_map: dict[int, dict[str, Any]] = {}

    for idx, chunk in enumerate(chunks, 1):
        text = chunk.get("chunk_text", "")
        if not text:
            continue

        label = _build_citation_label(idx, chunk)
        parts.append(f"{label}\n{text}")

        metadata = chunk.get("metadata") or {}
        citation_map[idx] = {
            "id": str(chunk.get("id", "")),
            "label": label,
            "source": metadata.get("source", ""),
            "pages": metadata.get("pages", []),
            "chunk_index": chunk.get("chunk_index"),
            "source_type": chunk.get("source_type", ""),
            "chunk_text": text[:500],
        }

    context_text = "\n\n".join(parts)
    if len(context_text) > _MAX_CONTEXT_CHARS:
        context_text = context_text[:_MAX_CONTEXT_CHARS]
        logger.warning(
            "Eval context truncated to %d chars (had %d labels)",
            _MAX_CONTEXT_CHARS, len(parts),
        )
    return context_text, citation_map


async def _acompletion_with_fallback(
    model: str,
    messages: list[dict[str, Any]],
    *,
    connection_kwargs: dict[str, Any] | None = None,
    **kwargs: Any,
) -> Any:
    """Call ``acompletion`` with automatic fallback to the system primary LLM.

    If the first attempt fails (model not found, provider down, etc.),
    resolves the system primary model and retries once.  When the
    fallback also fails the original error is re-raised.

    ``api_base`` is explicitly included in every call (defaulting to
    ``None``) so that litellm's shared httpx client does not leak a
    cached base URL from a previous provider (e.g. Ollama → Vertex AI).
    """
    call_kwargs = dict(connection_kwargs or {})
    call_kwargs.setdefault("api_base", None)
    try:
        return await counted_answer(model, acompletion(model=model, messages=messages, **call_kwargs, **kwargs))
    except Exception as primary_err:
        logger.warning(
            "LLM call failed with model %s: %s — falling back to system primary",
            model, type(primary_err).__name__,
        )
        try:
            fallback_model = await get_system_llm_model_string("primary")
            if fallback_model and fallback_model != model:
                fallback_conn = dict(await resolve_model_connection(fallback_model))
                fallback_conn.setdefault("api_base", None)
                return await counted_answer(
                    fallback_model, acompletion(model=fallback_model, messages=messages, **fallback_conn, **kwargs),
                )
        except Exception as fallback_err:
            logger.error("Fallback LLM call also failed: %s", type(fallback_err).__name__)
        raise primary_err


_ANSWER_SYSTEM_PROMPT = (
    "You are a precise question-answering assistant. You MUST follow "
    "these rules strictly:\n"
    "1. Answer ONLY using information from the provided context passages.\n"
    "2. Each passage starts with a label like [1: filename.pdf, p.3]. "
    "After every factual claim, you MUST append the label of the passage "
    "that supports it, e.g., 'MFA is mandatory [1: Policy.pdf, p.2].'\n"
    "3. Every sentence that contains a factual claim MUST have at least "
    "one citation. Sentences without citations will be penalised.\n"
    "4. If multiple passages support a claim, cite all of them.\n"
    "5. Do NOT invent information beyond what the passages contain."
)


async def _generate_answer(
    question: str,
    context: str,
    model: str,
    *,
    connection_kwargs: dict[str, Any] | None = None,
) -> tuple[str, int]:
    """Generate an answer using labeled context with inline citations.

    Uses a system message to enforce citation discipline and a user
    message that presents the context passages and question.
    """
    if not context:
        return "No relevant context found.", 0

    user_msg = (
        f"Context passages:\n{context}\n\n"
        f"Question: {question}\n\n"
        "Answer (cite every claim):"
    )
    try:
        response = await _acompletion_with_fallback(
            model,
            [
                {"role": "system", "content": _ANSWER_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            connection_kwargs=connection_kwargs,
            temperature=0.0,
        )
        answer = response.choices[0].message.content.strip()
        tokens = response.usage.total_tokens if response.usage else 0
        return answer, tokens
    except Exception as e:
        logger.error("Answer generation failed: %s", type(e).__name__)
        return f"Error generating answer: {e}", 0


_FAITHFULNESS_SYSTEM_PROMPT = (
    "You are a strict evaluation judge. You will be given a Context, a "
    "Question, and an Answer. Score how faithfully the Answer is derived "
    "from the Context.\n\n"
    "Scoring guide:\n"
    "  1.0 = every claim in the answer is directly supported by the context\n"
    "  0.5 = roughly half the claims are supported, the rest are not\n"
    "  0.0 = the answer is completely fabricated with no support\n\n"
    "You MUST respond with ONLY a single decimal number between 0.0 and "
    "1.0. Do NOT include any explanation, words, or reasoning — just the "
    "number."
)


async def _score_faithfulness(
    question: str,
    answer: str,
    context: str,
    model: str,
    *,
    connection_kwargs: dict[str, Any] | None = None,
) -> float:
    """Score how faithfully the answer is derived from the context (0-1).

    The full context is sent to the judge (up to ``_MAX_CONTEXT_CHARS``)
    to avoid losing information that may support claims in the answer.
    Uses robust float extraction to handle verbose LLM responses.
    """
    if not context or not answer:
        return 0.0

    user_msg = (
        f"Context:\n{context[:_MAX_CONTEXT_CHARS]}\n\n"
        f"Question: {question}\n\n"
        f"Answer: {answer}"
    )
    try:
        response = await _acompletion_with_fallback(
            model,
            [
                {"role": "system", "content": _FAITHFULNESS_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            connection_kwargs=connection_kwargs,
            temperature=0.0,
        )
        score_str = response.choices[0].message.content.strip()
        score = _extract_score(score_str)
        if score is not None:
            return score
        logger.warning(
            "Could not extract faithfulness score from LLM response: %r",
            score_str[:200],
        )
        return 0.0
    except Exception as e:
        logger.warning("Faithfulness scoring failed: %s", type(e).__name__)
        return 0.0
