"""RAGAS-based evaluation scoring for RAG pipelines.

Wraps the ``ragas`` library to compute five standard metrics:
faithfulness, answer_relevancy, context_precision, context_recall,
and answer_correctness.

Falls back to a lightweight LLM-judge faithfulness score when the
``ragas`` library is unavailable or an error occurs.
"""

import time
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

RAGAS_METRICS = [
    "faithfulness",
    "answer_relevancy",
    "context_precision",
    "context_recall",
    "answer_correctness",
]


async def score_batch(
    questions: list[str],
    answers: list[str],
    contexts: list[list[str]],
    ground_truths: list[str],
    *,
    evaluator_model: str,
    connection_kwargs: dict[str, Any] | None = None,
) -> list[dict[str, float]]:
    """Score each (question, answer, context, ground_truth) tuple.

    Returns a list of dicts, one per item, with keys matching
    ``RAGAS_METRICS``.  On failure, falls back to returning empty
    dicts so the caller can detect the absence of RAGAS data.
    """
    t_start = time.monotonic()
    logger.info(
        "ragas_scorer.score_batch: %d items, evaluator=%s",
        len(questions), evaluator_model,
    )

    try:
        return await _score_with_ragas(
            questions, answers, contexts, ground_truths,
            evaluator_model=evaluator_model,
            connection_kwargs=connection_kwargs,
        )
    except Exception as e:
        logger.warning("RAGAS scoring failed, returning empty scores: %s", type(e).__name__)
        return [{} for _ in questions]
    finally:
        elapsed = time.monotonic() - t_start
        logger.info("ragas_scorer.score_batch completed in %.2fs", elapsed)


async def _score_with_ragas(
    questions: list[str],
    answers: list[str],
    contexts: list[list[str]],
    ground_truths: list[str],
    *,
    evaluator_model: str,
    connection_kwargs: dict[str, Any] | None = None,
) -> list[dict[str, float]]:
    """Run RAGAS evaluate() and reshape into per-item dicts."""
    from datasets import Dataset
    from ragas import evaluate
    from ragas.metrics import (
        answer_correctness,
        answer_relevancy,
        context_precision,
        context_recall,
        faithfulness,
    )
    from ragas.llms import LangchainLLMWrapper
    from langchain_core.language_models import BaseChatModel

    llm = _build_langchain_llm(evaluator_model, connection_kwargs=connection_kwargs)
    wrapped_llm = LangchainLLMWrapper(llm)

    ds = Dataset.from_dict({
        "question": questions,
        "answer": answers,
        "contexts": contexts,
        "ground_truth": ground_truths,
    })

    metrics = [
        faithfulness,
        answer_relevancy,
        context_precision,
        context_recall,
        answer_correctness,
    ]

    result = evaluate(
        dataset=ds,
        metrics=metrics,
        llm=wrapped_llm,
    )

    df = result.to_pandas()
    scores: list[dict[str, float]] = []
    for _, row in df.iterrows():
        item: dict[str, float] = {}
        for metric_name in RAGAS_METRICS:
            val = row.get(metric_name)
            if val is not None:
                try:
                    item[metric_name] = float(val)
                except (TypeError, ValueError):
                    pass
        scores.append(item)

    return scores


def _build_langchain_llm(
    model: str,
    *,
    connection_kwargs: dict[str, Any] | None = None,
) -> "BaseChatModel":
    """Build a LangChain chat model via LiteLLM for the evaluator."""
    from app.features.workflow.llm_provider import init_chat_llm
    return init_chat_llm({"model": model, "temperature": 0.0, **(connection_kwargs or {})})
