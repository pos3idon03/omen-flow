"""LLM-as-Judge for workflow accuracy evaluation.

Compares a workflow's actual output against the expected golden output
and scores across three dimensions: Correctness, Completeness, and Quality.
Uses the same fallback-chain pattern as ``llm_judge.py`` and ``task_judge.py``.
"""

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

from litellm import acompletion

from app.features.llm_vendor import pricing_manager
from app.features.observability import activity_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_PASS_THRESHOLD = 0.7

ACCURACY_JUDGE_SYSTEM_PROMPT = """\
You are an impartial accuracy auditor for an AI workflow system. You compare \
the workflow's actual output against a known-good expected output and score \
the result. You must return ONLY valid JSON — no markdown, no commentary.

The expected output may include extracted text from reference documents \
(PDFs, spreadsheets, images). Treat the document text as part of the \
expected output when scoring.

Score each dimension from 0.0 to 1.0 and provide a concise explanation \
(one or two sentences) for each score.

Dimensions:
1. Correctness — Does the actual output convey the same factual information \
and reach the same conclusions as the expected output? Minor wording \
differences are acceptable; factual discrepancies are not.
2. Completeness — Does the actual output cover all key points present in the \
expected output? Penalise missing information but do not penalise extra \
relevant detail.
3. Quality — Is the actual output well-structured, coherent, and free of \
hallucinations or irrelevant content? Evaluate tone and formatting \
appropriateness.

Derive an overall score as a weighted average: \
Correctness 50%, Completeness 30%, Quality 20%.

Determine "passed" as true when overall_score >= {pass_threshold}.

Return format:
{{
  "passed": true or false,
  "overall_score": <float 0.0-1.0>,
  "dimensions": [
    {{"name": "Correctness", "score": <float>, "explanation": "<str>"}},
    {{"name": "Completeness", "score": <float>, "explanation": "<str>"}},
    {{"name": "Quality", "score": <float>, "explanation": "<str>"}}
  ],
  "explanation": "One-sentence summary of the verdict."
}}
"""

_INPUT_LIMIT = 2000
_OUTPUT_LIMIT = 3000
_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}", re.DOTALL)


@dataclass
class DimensionResult:
    name: str
    score: float
    explanation: str


@dataclass
class AccuracyJudgement:
    passed: bool
    overall_score: float
    dimensions: list[DimensionResult] = field(default_factory=list)
    explanation: str = ""


def _build_user_prompt(
    input_message: str,
    expected_output: str,
    actual_output: str,
    expected_attachments: list[dict[str, Any]] | None = None,
) -> str:
    parts = [
        f"Input message:\n{input_message[:_INPUT_LIMIT]}",
        f"Expected output:\n{expected_output[:_OUTPUT_LIMIT]}",
    ]
    if expected_attachments:
        for att in expected_attachments:
            text = att.get("extracted_text") or att.get("ocr_text") or ""
            if text:
                name = att.get("original_name", "attachment")
                parts.append(f"Expected reference document ({name}):\n{text[:_OUTPUT_LIMIT]}")
    parts.append(f"Actual output:\n{actual_output[:_OUTPUT_LIMIT]}")
    return "\n\n".join(parts)


def _parse_judge_json(raw: str) -> dict[str, Any]:
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    match = _JSON_BLOCK_RE.search(raw)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    raise json.JSONDecodeError("Could not extract valid JSON from judge response", raw, 0)


async def _get_ordered_models() -> list[dict[str, Any]]:
    """Load the full primary -> secondary -> tertiary chain from DB settings."""
    try:
        from app.features.settings.settings_manager import (
            get_ordered_system_llm_model_strings,
        )
        return await get_ordered_system_llm_model_strings()
    except Exception as exc:
        logger.warning("Failed to load system LLM model list for accuracy judge: %s", exc)
        from app.utils.config import get_llm_config
        return [{"model": get_llm_config()["model"]}]


async def _acompletion_with_fallback(
    *,
    messages: list[dict[str, str]],
    temperature: float = 0.0,
    max_tokens: int = 1024,
    response_format: dict[str, str] | None = None,
) -> tuple[Any, str]:
    """Try system LLMs in priority order (primary -> secondary -> tertiary).

    Resolves the full model chain from DB system settings.
    Returns ``(response, model_used)`` on success.
    Raises the last exception when all tiers are exhausted.
    """
    kwargs: dict[str, Any] = dict(
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    if response_format:
        kwargs["response_format"] = response_format

    tier_labels = ("primary", "secondary", "tertiary", "fallback-3")
    model_entries = await _get_ordered_models()
    last_exc: Exception = RuntimeError("no LLM call attempted")

    for idx, entry in enumerate(model_entries):
        tier = tier_labels[idx] if idx < len(tier_labels) else f"fallback-{idx}"
        model = entry["model"]
        call_kwargs = dict(kwargs)
        if entry.get("api_key"):
            call_kwargs["api_key"] = entry["api_key"]
        try:
            if idx > 0:
                logger.info("Accuracy judge: falling back to %s model (%s)", tier, model)
            resp = await acompletion(model=model, **call_kwargs)
            return resp, model
        except Exception as exc:
            logger.warning(
                "Accuracy judge %s model failed (%s: %s), trying next",
                tier, type(exc).__name__, exc,
            )
            last_exc = exc

    raise last_exc


async def _log_judge_usage(
    response: Any,
    *,
    model: str,
    workflow_id: str,
    workflow_name: str,
) -> None:
    usage = getattr(response, "usage", None)
    prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
    total_tokens = int(getattr(usage, "total_tokens", 0) or 0) or (prompt_tokens + completion_tokens)
    runtime_model = str(getattr(response, "model", "") or model)

    pricing = await pricing_manager.calculate_usage_cost(
        model_name=model,
        runtime_model_name=runtime_model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )

    await activity_manager.log_event(
        workflow_id=workflow_id or None,
        workflow_name=workflow_name,
        thread_id="accuracy_eval",
        source="accuracy_evaluation",
        event_type="llm_response",
        actor_name="accuracy_judge",
        node_name="accuracy_judge",
        node_type="accuracy_evaluation",
        model_name=str(pricing.get("model_name") or runtime_model or model),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        prompt_tokens_cost=float(pricing.get("prompt_tokens_cost") or 0.0),
        completion_tokens_cost=float(pricing.get("completion_tokens_cost") or 0.0),
        total_cost=float(pricing.get("total_cost") or 0.0),
    )


async def evaluate_scenario(
    input_message: str,
    expected_output: str,
    actual_output: str,
    *,
    pass_threshold: float | None = None,
    workflow_id: str = "",
    workflow_name: str = "",
    expected_output_attachments: list[dict[str, Any]] | None = None,
) -> AccuracyJudgement:
    """Score a single scenario comparing expected vs actual workflow output."""
    threshold = pass_threshold or float(
        os.getenv("ACCURACY_PASS_THRESHOLD", str(DEFAULT_PASS_THRESHOLD))
    )

    system_prompt = ACCURACY_JUDGE_SYSTEM_PROMPT.format(pass_threshold=threshold)
    user_prompt = _build_user_prompt(
        input_message, expected_output, actual_output,
        expected_attachments=expected_output_attachments,
    )

    try:
        response, model = await _acompletion_with_fallback(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.0,
            max_tokens=1024,
            response_format={"type": "json_object"},
        )
    except Exception as exc:
        logger.error("Accuracy judge call failed (all tiers exhausted): %s", exc)
        return AccuracyJudgement(
            passed=False,
            overall_score=0.0,
            dimensions=[
                DimensionResult("Correctness", 0.0, f"Judge failed: {exc}"),
                DimensionResult("Completeness", 0.0, f"Judge failed: {exc}"),
                DimensionResult("Quality", 0.0, f"Judge failed: {exc}"),
            ],
            explanation=f"LLM judge call failed: {exc}",
        )

    try:
        await _log_judge_usage(
            response, model=model,
            workflow_id=workflow_id, workflow_name=workflow_name,
        )
    except Exception as exc:
        logger.warning("Failed to log accuracy judge usage: %s", exc)

    raw = response.choices[0].message.content or "{}"
    try:
        result = _parse_judge_json(raw)
    except json.JSONDecodeError:
        logger.error("Accuracy judge returned invalid JSON: %s", raw[:500])
        return AccuracyJudgement(
            passed=False,
            overall_score=0.0,
            dimensions=[
                DimensionResult("Correctness", 0.0, "Judge produced invalid output."),
                DimensionResult("Completeness", 0.0, "Judge produced invalid output."),
                DimensionResult("Quality", 0.0, "Judge produced invalid output."),
            ],
            explanation="LLM judge returned unparseable JSON.",
        )

    overall = float(result.get("overall_score", 0.0))
    passed = result.get("passed", overall >= threshold)
    dims = [
        DimensionResult(
            name=d.get("name", "Unknown"),
            score=float(d.get("score", 0.0)),
            explanation=d.get("explanation", ""),
        )
        for d in result.get("dimensions", [])
    ]
    if not dims:
        dims = [
            DimensionResult("Correctness", overall, "Derived from overall."),
            DimensionResult("Completeness", overall, "Derived from overall."),
            DimensionResult("Quality", overall, "Derived from overall."),
        ]

    return AccuracyJudgement(
        passed=bool(passed),
        overall_score=overall,
        dimensions=dims,
        explanation=result.get("explanation", ""),
    )
