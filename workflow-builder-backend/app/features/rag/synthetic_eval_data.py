"""Synthetic ground-truth Q/A generation from indexed chunks and graph triples.

Pipeline:
1. Sample chunks from vector_dal and triples from neo4j_dal.
2. For each sample, prompt LLM to generate Q/A + evidence chunk IDs.
3. Validate with a second LLM pass (optional separate model).
4. Deduplicate against existing questions.
5. Persist accepted items via evaluation_dal.
"""

import json
import random
import time
from typing import Any

from litellm import acompletion

from app.dal import evaluation_dal, neo4j_dal, vector_dal
from app.dal.neo4j_dal import get_database_name
from app.features.rag.embedding_manager import resolve_model_connection
from app.features.rag.model_resolver import resolve_rag_llm_model
from app.utils.logger import get_logger
from app.utils.model_calls import counted_answer, counted_as

logger = get_logger(__name__)

DIFFICULTY_TYPES = ["single_fact", "multi_hop", "unanswerable", "ambiguous"]

_GENERATION_SYSTEM_PROMPT = (
    "You are a QA dataset generator. Given source material, generate a "
    "question and its expected answer.\n\n"
    "Rules:\n"
    "- The question must be answerable (or intentionally unanswerable if "
    "difficulty is 'unanswerable') from the provided material.\n"
    "- For 'multi_hop' difficulty, the question should require combining "
    "information from multiple chunks.\n"
    "- For 'ambiguous' difficulty, the question should have more than one "
    "reasonable interpretation.\n"
    "- Return valid JSON with keys: question, expected_answer, "
    "source_chunk_ids (list of chunk IDs used).\n"
    "- Return ONLY valid JSON, no explanation."
)

_VALIDATION_SYSTEM_PROMPT = (
    "You are a QA validation judge. Given a question, expected answer, and "
    "source chunks, decide if the pair is valid.\n\n"
    "Rules:\n"
    "- 'valid' if the answer is supported by the source chunks and the "
    "question is clear.\n"
    "- 'invalid' if the answer is hallucinated, the question is nonsensical, "
    "or the source chunks don't support the answer.\n"
    "Return valid JSON: {\"valid\": true/false, \"reason\": \"...\"}\n"
    "Return ONLY valid JSON."
)


@counted_as("knowledge_evaluation")
async def generate_synthetic_questions(
    store_id: str,
    *,
    count: int = 10,
    difficulty_mix: dict[str, float] | None = None,
    llm_model: str | None = None,
    validator_model: str | None = None,
    auto_approve: bool = False,
) -> dict[str, Any]:
    """Generate synthetic Q/A pairs from a RAG store's indexed data.

    Returns dict with ``generated``, ``accepted``, ``rejected``, ``items``.
    """
    t_start = time.monotonic()
    llm_model = await resolve_rag_llm_model(llm_model)
    validator_model = validator_model or llm_model
    difficulty_mix = difficulty_mix or {
        "single_fact": 0.4,
        "multi_hop": 0.3,
        "unanswerable": 0.1,
        "ambiguous": 0.2,
    }

    logger.info(
        "generate_synthetic: store=%s count=%d model=%s validator=%s",
        store_id, count, llm_model, validator_model,
    )

    llm_conn = await resolve_model_connection(llm_model)
    validator_conn = (
        await resolve_model_connection(validator_model)
        if validator_model != llm_model else llm_conn
    )

    samples = await _sample_source_material(store_id, count * 2)
    if not samples:
        logger.warning("No source material found for store %s", store_id)
        return {"generated": 0, "accepted": 0, "rejected": 0, "items": []}

    existing_questions = await _load_existing_questions(store_id)
    difficulty_plan = _plan_difficulties(count, difficulty_mix)

    generated = 0
    accepted_rows: list[dict[str, Any]] = []
    rejected = 0

    for idx, difficulty in enumerate(difficulty_plan):
        if idx >= len(samples):
            break

        sample = samples[idx]
        qa = await _generate_one(sample, difficulty, llm_model, llm_conn)
        if not qa:
            rejected += 1
            continue
        generated += 1

        if _is_duplicate(qa["question"], existing_questions):
            logger.info("Skipping a duplicate question")
            rejected += 1
            continue

        is_valid = await _validate_one(qa, sample, validator_model, validator_conn)
        if not is_valid:
            rejected += 1
            continue

        status = "approved" if auto_approve else "pending"
        row = {
            "rag_store_id": store_id,
            "question": qa["question"],
            "expected_answer": qa["expected_answer"],
            "source_chunk_ids": qa.get("source_chunk_ids", []),
            "is_synthetic": True,
            "generation_model": llm_model,
            "status": status,
            "difficulty": difficulty,
            "category": difficulty,
        }
        accepted_rows.append(row)
        existing_questions.add(qa["question"].strip().lower())

    saved = await evaluation_dal.create_questions_batch(accepted_rows)

    elapsed = time.monotonic() - t_start
    logger.info(
        "generate_synthetic complete: generated=%d accepted=%d rejected=%d "
        "saved=%d in %.2fs",
        generated, len(accepted_rows), rejected, len(saved), elapsed,
    )

    return {
        "generated": generated,
        "accepted": len(saved),
        "rejected": rejected,
        "items": saved,
    }


async def _sample_source_material(
    store_id: str,
    max_samples: int,
) -> list[dict[str, Any]]:
    """Gather chunks and triples from the store for question generation."""
    samples: list[dict[str, Any]] = []

    try:
        chunk_result = (
            __import__("app.dal.database", fromlist=["db_manager"])
            .db_manager.table("rag_embeddings")
            .select("id, chunk_text, chunk_index, metadata")
            .eq("rag_store_id", store_id)
            .limit(max_samples)
            .execute()
        )
        for row in chunk_result.data or []:
            samples.append({
                "type": "chunk",
                "id": str(row["id"]),
                "text": row.get("chunk_text", ""),
                "metadata": row.get("metadata", {}),
            })
    except Exception as e:
        logger.warning("Failed to sample chunks: %s", type(e).__name__)

    try:
        neo4j_db = get_database_name()
        triples = await neo4j_dal.query_subgraph(
            "", database=neo4j_db, limit=max_samples // 2, store_id=store_id,
        )
        for t in triples:
            src = t.get("source", "")
            rel = t.get("relationship", "")
            tgt = t.get("target", "")
            if src and tgt:
                samples.append({
                    "type": "triple",
                    "id": f"graph:{src}-{rel}-{tgt}",
                    "text": f"{src} --[{rel}]--> {tgt}" if rel else f"{src} (related to) {tgt}",
                    "metadata": t,
                })
    except Exception as e:
        logger.warning("Failed to sample triples: %s", type(e).__name__)

    random.shuffle(samples)
    return samples[:max_samples]


async def _load_existing_questions(store_id: str) -> set[str]:
    rows = await evaluation_dal.list_questions(store_id)
    return {r.get("question", "").strip().lower() for r in rows}


def _plan_difficulties(
    count: int,
    mix: dict[str, float],
) -> list[str]:
    """Distribute *count* across difficulty types according to *mix* ratios."""
    plan: list[str] = []
    total_weight = sum(mix.values()) or 1.0
    for dtype, weight in mix.items():
        n = max(1, round(count * weight / total_weight))
        plan.extend([dtype] * n)
    random.shuffle(plan)
    return plan[:count]


async def _generate_one(
    sample: dict[str, Any],
    difficulty: str,
    llm_model: str,
    connection_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Ask the LLM to produce one Q/A from a sample."""
    user_msg = (
        f"Difficulty: {difficulty}\n\n"
        f"Source material:\n"
        f"[{sample['id']}] {sample['text'][:1500]}\n\n"
        f"Generate one question-answer pair."
    )
    try:
        response = await counted_answer(llm_model, acompletion(
            model=llm_model,
            messages=[
                {"role": "system", "content": _GENERATION_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.7,
            **(connection_kwargs or {}),
        ))
        raw = response.choices[0].message.content.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0]
        data = json.loads(raw)
        if "question" in data and "expected_answer" in data:
            if not data.get("source_chunk_ids"):
                data["source_chunk_ids"] = [sample["id"]]
            return data
    except Exception as e:
        logger.warning("Generation failed for sample %s: %s", sample["id"], type(e).__name__)
    return None


def _is_duplicate(question: str, existing: set[str]) -> bool:
    return question.strip().lower() in existing


async def _validate_one(
    qa: dict[str, Any],
    sample: dict[str, Any],
    validator_model: str,
    connection_kwargs: dict[str, Any] | None = None,
) -> bool:
    """Second-pass LLM validation of a generated Q/A pair."""
    user_msg = (
        f"Question: {qa['question']}\n"
        f"Expected answer: {qa['expected_answer']}\n\n"
        f"Source chunk:\n{sample['text'][:1500]}"
    )
    try:
        response = await counted_answer(validator_model, acompletion(
            model=validator_model,
            messages=[
                {"role": "system", "content": _VALIDATION_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.0,
            **(connection_kwargs or {}),
        ))
        raw = response.choices[0].message.content.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0]
        result = json.loads(raw)
        return bool(result.get("valid", False))
    except Exception as e:
        logger.warning("Validation failed: %s", type(e).__name__)
        return False
