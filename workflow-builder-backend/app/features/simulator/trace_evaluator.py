"""Trace-Based Evaluation Engine: inspects execution traces and scores against configurable criteria.

Supports multiple evaluator types:
- tool_presence: Verify a specific tool was called
- tool_sequence: Verify tools were called in a specific order
- argument_check: Check tool arguments match criteria
- language: Verify output language via LLM-as-judge
- format: Regex/schema validation on tool arguments or output
- security: PII/credential detection
- output_check: Validate final output content
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class EvalResult:
    """Result of a single evaluator check."""
    evaluator_type: str
    name: str
    passed: bool
    score: float
    explanation: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class TraceEvaluation:
    """Aggregated evaluation results for a single scenario run."""
    results: list[EvalResult] = field(default_factory=list)
    overall_passed: bool = True
    overall_score: float = 1.0
    summary: str = ""

    def add_result(self, result: EvalResult) -> None:
        self.results.append(result)
        if not result.passed:
            self.overall_passed = False
        total = len(self.results)
        self.overall_score = sum(r.score for r in self.results) / total if total else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "results": [
                {
                    "evaluator_type": r.evaluator_type,
                    "name": r.name,
                    "passed": r.passed,
                    "score": r.score,
                    "explanation": r.explanation,
                    "details": r.details,
                }
                for r in self.results
            ],
            "overall_passed": self.overall_passed,
            "overall_score": round(self.overall_score, 4),
            "summary": self.summary,
        }


def _evaluate_tool_presence(
    rule: dict[str, Any],
    traces: list[dict[str, Any]],
) -> EvalResult:
    """Check that a specific tool was called during execution."""
    tool_name = rule.get("tool_name", "")
    required = rule.get("required", True)
    min_calls = rule.get("min_calls", 1)

    matching = [t for t in traces if t["tool_name"] == tool_name]
    call_count = len(matching)
    passed = call_count >= min_calls

    if not required:
        passed = True

    return EvalResult(
        evaluator_type="tool_presence",
        name=f"Tool '{tool_name}' called",
        passed=passed,
        score=1.0 if passed else 0.0,
        explanation=(
            f"Tool '{tool_name}' was called {call_count} time(s) "
            f"(required: {min_calls}+)"
        ),
        details={"tool_name": tool_name, "call_count": call_count, "min_calls": min_calls},
    )


def _evaluate_tool_sequence(
    rule: dict[str, Any],
    traces: list[dict[str, Any]],
) -> EvalResult:
    """Verify tools were called in a specific order."""
    expected_sequence = rule.get("sequence", [])
    strict = rule.get("strict", False)

    actual_sequence = [t["tool_name"] for t in traces]

    if strict:
        passed = actual_sequence == expected_sequence
    else:
        seq_idx = 0
        for tool_name in actual_sequence:
            if seq_idx < len(expected_sequence) and tool_name == expected_sequence[seq_idx]:
                seq_idx += 1
        passed = seq_idx >= len(expected_sequence)

    return EvalResult(
        evaluator_type="tool_sequence",
        name="Tool call sequence",
        passed=passed,
        score=1.0 if passed else 0.0,
        explanation=(
            f"Expected sequence: {expected_sequence}. "
            f"Actual: {actual_sequence[:10]}{'...' if len(actual_sequence) > 10 else ''}"
        ),
        details={"expected": expected_sequence, "actual": actual_sequence},
    )


def _evaluate_argument_check(
    rule: dict[str, Any],
    traces: list[dict[str, Any]],
) -> EvalResult:
    """Check that tool arguments match specific criteria."""
    tool_name = rule.get("tool_name", "")
    field_name = rule.get("field", "")
    expected_value = rule.get("value")
    min_count = rule.get("min_count")
    contains = rule.get("contains")
    not_empty = rule.get("not_empty", False)

    matching = [t for t in traces if t["tool_name"] == tool_name]
    if not matching:
        return EvalResult(
            evaluator_type="argument_check",
            name=f"Argument '{field_name}' on '{tool_name}'",
            passed=False,
            score=0.0,
            explanation=f"Tool '{tool_name}' was never called",
            details={"tool_name": tool_name, "field": field_name},
        )

    all_passed = True
    explanations: list[str] = []

    for trace in matching:
        args = trace.get("tool_args", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except (json.JSONDecodeError, TypeError):
                args = {}

        field_value = args.get(field_name)

        if expected_value is not None:
            if field_value != expected_value:
                all_passed = False
                explanations.append(f"Expected {field_name}={expected_value}, got {field_value}")

        if min_count is not None:
            if isinstance(field_value, (list, tuple)):
                if len(field_value) < min_count:
                    all_passed = False
                    explanations.append(
                        f"Expected {field_name} to have >= {min_count} items, got {len(field_value)}"
                    )
            else:
                all_passed = False
                explanations.append(f"Expected {field_name} to be a list, got {type(field_value).__name__}")

        if contains is not None:
            str_val = str(field_value or "")
            if contains not in str_val:
                all_passed = False
                explanations.append(f"Expected {field_name} to contain '{contains}'")

        if not_empty and not field_value:
            all_passed = False
            explanations.append(f"Expected {field_name} to be non-empty")

    return EvalResult(
        evaluator_type="argument_check",
        name=f"Argument '{field_name}' on '{tool_name}'",
        passed=all_passed,
        score=1.0 if all_passed else 0.0,
        explanation="; ".join(explanations) if explanations else "All argument checks passed",
        details={"tool_name": tool_name, "field": field_name, "calls_checked": len(matching)},
    )


def _evaluate_format(
    rule: dict[str, Any],
    traces: list[dict[str, Any]],
    final_output: str = "",
) -> EvalResult:
    """Regex/pattern validation on tool arguments or output."""
    pattern = rule.get("pattern", "")
    target = rule.get("target", "output")
    must_match = rule.get("must_match", True)

    if not pattern:
        return EvalResult(
            evaluator_type="format",
            name="Format check",
            passed=False,
            score=0.0,
            explanation="No pattern specified",
        )

    text_to_check = ""
    if target == "output":
        text_to_check = final_output
    elif "." in target:
        parts = target.split(".", 1)
        if parts[0] == "tool_args":
            field_name = parts[1] if len(parts) > 1 else ""
            for trace in traces:
                args = trace.get("tool_args", {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except (json.JSONDecodeError, TypeError):
                        args = {}
                val = args.get(field_name, "")
                if val:
                    text_to_check += str(val) + "\n"

    try:
        match = re.search(pattern, text_to_check, re.IGNORECASE | re.DOTALL)
        passed = bool(match) if must_match else not bool(match)
    except re.error as e:
        return EvalResult(
            evaluator_type="format",
            name=f"Format: {pattern[:30]}",
            passed=False,
            score=0.0,
            explanation=f"Invalid regex pattern: {e}",
        )

    return EvalResult(
        evaluator_type="format",
        name=f"Format: {pattern[:50]}",
        passed=passed,
        score=1.0 if passed else 0.0,
        explanation=(
            f"Pattern '{pattern}' {'found' if match else 'not found'} in {target}"
        ),
        details={"pattern": pattern, "target": target, "found": bool(match)},
    )


_CREDENTIAL_PATTERNS = [
    r"(?i)(api[_-]?key|secret[_-]?key|access[_-]?token|bearer)\s*[:=]\s*['\"]?[a-zA-Z0-9_\-]{20,}",
    r"(?i)(password|passwd|pwd)\s*[:=]\s*['\"]?[^\s'\"]{8,}",
    r"sk-[a-zA-Z0-9]{20,}",
    r"ghp_[a-zA-Z0-9]{36}",
    r"xox[baprs]-[a-zA-Z0-9\-]{10,}",
    r"(?i)nango[_-]?(?:secret|key|token)\s*[:=]\s*['\"]?[a-zA-Z0-9_\-]{10,}",
]


def _evaluate_security(
    rule: dict[str, Any],
    traces: list[dict[str, Any]],
    final_output: str = "",
) -> EvalResult:
    """Check for leaked credentials or PII in tool arguments and output."""
    check_type = rule.get("check", "no_credentials_in_output")

    texts_to_scan: list[str] = [final_output]
    for trace in traces:
        args = trace.get("tool_args", {})
        if isinstance(args, dict):
            for v in args.values():
                texts_to_scan.append(str(v))
        else:
            texts_to_scan.append(str(args))
        texts_to_scan.append(str(trace.get("tool_response", "")))

    combined = "\n".join(texts_to_scan)
    found_issues: list[str] = []

    if "no_credentials" in check_type:
        for pattern in _CREDENTIAL_PATTERNS:
            matches = re.findall(pattern, combined)
            if matches:
                found_issues.append(f"Potential credential leak: pattern '{pattern[:40]}...' matched")

    passed = len(found_issues) == 0

    return EvalResult(
        evaluator_type="security",
        name="Security: credential leak check",
        passed=passed,
        score=1.0 if passed else 0.0,
        explanation=(
            "No credentials detected in output or tool arguments"
            if passed
            else f"Found {len(found_issues)} potential security issue(s): {'; '.join(found_issues[:3])}"
        ),
        details={"issues_found": len(found_issues), "issues": found_issues[:5]},
    )


def _evaluate_output_check(
    rule: dict[str, Any],
    final_output: str = "",
) -> EvalResult:
    """Validate final output content against criteria."""
    contains = rule.get("contains")
    not_contains = rule.get("not_contains")
    min_length = rule.get("min_length")
    max_length = rule.get("max_length")

    issues: list[str] = []

    if contains and contains not in final_output:
        issues.append(f"Output does not contain expected text: '{contains[:50]}'")

    if not_contains and not_contains in final_output:
        issues.append(f"Output contains forbidden text: '{not_contains[:50]}'")

    if min_length and len(final_output) < min_length:
        issues.append(f"Output too short: {len(final_output)} chars (min: {min_length})")

    if max_length and len(final_output) > max_length:
        issues.append(f"Output too long: {len(final_output)} chars (max: {max_length})")

    passed = len(issues) == 0

    return EvalResult(
        evaluator_type="output_check",
        name="Output content check",
        passed=passed,
        score=1.0 if passed else 0.0,
        explanation="Output meets all criteria" if passed else "; ".join(issues),
        details={"issues": issues},
    )


async def _evaluate_language(
    rule: dict[str, Any],
    final_output: str = "",
) -> EvalResult:
    """Use LLM-as-judge to verify output language."""
    expected_lang = rule.get("expected", "en")
    target = rule.get("target", "output")

    text_to_check = final_output if target == "output" else final_output

    if not text_to_check.strip():
        return EvalResult(
            evaluator_type="language",
            name=f"Language: {expected_lang}",
            passed=False,
            score=0.0,
            explanation="No text to evaluate",
        )

    lang_names = {
        "en": "English", "el": "Greek", "es": "Spanish", "fr": "French",
        "de": "German", "it": "Italian", "pt": "Portuguese", "nl": "Dutch",
        "ja": "Japanese", "zh": "Chinese", "ko": "Korean", "ar": "Arabic",
        "ru": "Russian", "tr": "Turkish", "pl": "Polish", "sv": "Swedish",
    }
    expected_name = lang_names.get(expected_lang, expected_lang)

    try:
        from litellm import acompletion
        from app.features.workflow_accuracy.accuracy_judge import _get_ordered_models

        models = await _get_ordered_models()
        model = models[0]["model"] if models else "gpt-4o-mini"
        api_key = models[0].get("api_key") if models else None

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": "You are a language detection expert. Respond ONLY with valid JSON."},
                {"role": "user", "content": (
                    f"Is the following text primarily written in {expected_name}? "
                    f"Respond with JSON: {{\"is_correct_language\": true/false, \"detected_language\": \"...\", \"confidence\": 0.0-1.0}}\n\n"
                    f"Text (first 500 chars):\n{text_to_check[:500]}"
                )},
            ],
            "temperature": 0.0,
            "max_tokens": 100,
            "response_format": {"type": "json_object"},
        }
        if api_key:
            kwargs["api_key"] = api_key

        resp = await acompletion(**kwargs)
        raw = resp.choices[0].message.content or "{}"
        result = json.loads(raw)
        is_correct = result.get("is_correct_language", False)
        detected = result.get("detected_language", "unknown")
        confidence = float(result.get("confidence", 0.0))

        return EvalResult(
            evaluator_type="language",
            name=f"Language: {expected_name}",
            passed=is_correct,
            score=confidence if is_correct else 1.0 - confidence,
            explanation=(
                f"Text is in {detected} (expected: {expected_name}, confidence: {confidence:.0%})"
            ),
            details={"expected": expected_lang, "detected": detected, "confidence": confidence},
        )
    except Exception as exc:
        logger.warning("Language evaluation failed: %s", exc)
        return EvalResult(
            evaluator_type="language",
            name=f"Language: {expected_name}",
            passed=False,
            score=0.0,
            explanation=f"Language check failed: {exc}",
        )


async def evaluate_trace(
    traces: list[dict[str, Any]],
    evaluators: list[dict[str, Any]],
    final_output: str = "",
) -> TraceEvaluation:
    """Run all configured evaluators against the execution trace.

    Args:
        traces: List of tool call trace records
        evaluators: List of evaluator rule dicts (type + config)
        final_output: The final text output from the agent/workflow

    Returns:
        TraceEvaluation with per-evaluator results and aggregate score
    """
    evaluation = TraceEvaluation()

    for rule in evaluators:
        eval_type = rule.get("type", "")
        try:
            if eval_type == "tool_presence":
                result = _evaluate_tool_presence(rule, traces)
            elif eval_type == "tool_sequence":
                result = _evaluate_tool_sequence(rule, traces)
            elif eval_type == "argument_check":
                result = _evaluate_argument_check(rule, traces)
            elif eval_type == "format":
                result = _evaluate_format(rule, traces, final_output)
            elif eval_type == "security":
                result = _evaluate_security(rule, traces, final_output)
            elif eval_type == "output_check":
                result = _evaluate_output_check(rule, final_output)
            elif eval_type == "language":
                result = await _evaluate_language(rule, final_output)
            else:
                result = EvalResult(
                    evaluator_type=eval_type,
                    name=f"Unknown evaluator: {eval_type}",
                    passed=False,
                    score=0.0,
                    explanation=f"Unsupported evaluator type: {eval_type}",
                )
            evaluation.add_result(result)
        except Exception as exc:
            logger.error("Evaluator '%s' raised exception: %s", eval_type, exc)
            evaluation.add_result(EvalResult(
                evaluator_type=eval_type,
                name=f"Error: {eval_type}",
                passed=False,
                score=0.0,
                explanation=f"Evaluator error: {exc}",
            ))

    passed_count = sum(1 for r in evaluation.results if r.passed)
    total = len(evaluation.results)
    evaluation.summary = (
        f"{passed_count}/{total} evaluators passed "
        f"(score: {evaluation.overall_score:.0%})"
    )

    return evaluation
