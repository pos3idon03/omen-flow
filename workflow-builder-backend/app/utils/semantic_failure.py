"""Detect when an LLM response indicates a semantic task refusal or inability.

Used by agent_node to flip a technically-successful LLM call to a failure
status, and by supervisor_node as defense-in-depth when inspecting feedback.
"""

from __future__ import annotations

import json
import re

_FAILURE_STATUS_KEYS = ("status",)
_FAILURE_DIAGNOSIS_KEYS = ("failure_diagnosis", "failure_reason", "error", "error_message")

_REFUSAL_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bI\s+cannot\b", re.IGNORECASE),
    re.compile(r"\bI\s+can(?:'|\u2019)?t\b", re.IGNORECASE),
    re.compile(r"\bI(?:\s+(?:was|am)|(?:'|\u2019)?m)\s+unable\s+to\b", re.IGNORECASE),
    re.compile(r"\bmy\s+capabilities\s+are\s+limited\b", re.IGNORECASE),
    re.compile(r"\bI\s+do(?:n(?:'|\u2019)?t| not)\s+have\s+the\s+ability\b", re.IGNORECASE),
    re.compile(r"\bbeyond\s+my\s+(?:current\s+)?capabilities\b", re.IGNORECASE),
    re.compile(r"\bnot\s+(?:able|equipped)\s+to\b", re.IGNORECASE),
    re.compile(r"\boutsid(?:e|ing)\s+(?:of\s+)?my\s+(?:scope|capabilities)\b", re.IGNORECASE),
    re.compile(r"\bunable\s+to\s+process\b", re.IGNORECASE),
]

_SHORT_CONTENT_THRESHOLD = 600

_CODE_FENCE_RE = re.compile(
    r"```(?:json)?\s*\n(.*?)```",
    re.DOTALL,
)
_BARE_JSON_OBJ_RE = re.compile(
    r"\{[^{}]*\"status\"[^{}]*\}",
    re.DOTALL,
)


def _extract_json_candidates(content: str) -> list[str]:
    """Return JSON string candidates from code fences and bare objects."""
    candidates: list[str] = []

    stripped = content.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        candidates.append(stripped)

    for m in _CODE_FENCE_RE.finditer(content):
        block = m.group(1).strip()
        if block:
            candidates.append(block)

    for m in _BARE_JSON_OBJ_RE.finditer(content):
        obj = m.group(0).strip()
        if obj and obj not in candidates:
            candidates.append(obj)

    return candidates


def detect_semantic_failure(content: str) -> str | None:
    """Return a short reason if *content* signals a semantic refusal, else None.

    Detection strategy (applied in order):
    1. Extract JSON candidates from the content (plain JSON, code fences,
       embedded objects) and check for ``"status": "failure"``.
    2. For short responses (< 600 chars), check for common refusal phrases.
    """
    if not content or not content.strip():
        return None

    reason = _check_json_failure(content)
    if reason is not None:
        return reason

    return _check_refusal_phrases(content)


def _check_json_failure(content: str) -> str | None:
    """Try to parse JSON from *content* and look for a failure status field.

    Handles plain JSON, markdown code fences, and JSON objects embedded
    within surrounding text.
    """
    candidates = _extract_json_candidates(content)
    if not candidates:
        return None

    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue

        if isinstance(data, list):
            data = data[0] if data and isinstance(data[0], dict) else {}

        if not isinstance(data, dict):
            continue

        for key in _FAILURE_STATUS_KEYS:
            val = data.get(key)
            if isinstance(val, str) and val.strip().lower() == "failure":
                for diag_key in _FAILURE_DIAGNOSIS_KEYS:
                    diag = data.get(diag_key)
                    if isinstance(diag, str) and diag.strip():
                        return diag.strip()
                return "agent reported failure via structured output"

    return None


def _check_refusal_phrases(content: str) -> str | None:
    """Detect refusal phrases in short, non-substantive responses."""
    if len(content) > _SHORT_CONTENT_THRESHOLD:
        return None

    for pattern in _REFUSAL_PATTERNS:
        match = pattern.search(content)
        if match:
            start = max(0, match.start() - 20)
            end = min(len(content), match.end() + 80)
            snippet = content[start:end].strip()
            return snippet

    return None
