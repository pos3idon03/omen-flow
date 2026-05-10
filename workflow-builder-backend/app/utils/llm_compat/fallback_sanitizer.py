"""Sanitize LangChain message lists for cross-provider LLM fallback.

When the primary LLM (e.g. Gemini) fails and the system falls back to a
different provider (Anthropic, OpenAI), the conversation history may
contain provider-specific artefacts that the fallback provider rejects:

- **Anthropic** requires every ``tool_use`` block to have a matching
  ``tool_result`` immediately after.  Orphaned tool calls cause 400.
- **OpenAI** rejects messages where both the deprecated ``function_call``
  and the newer ``tool_calls`` fields are present on the same message.
- **Gemini-specific metadata** (``safety_ratings``, ``citation_metadata``,
  ``grounding_metadata``) is meaningless to other providers and inflates
  token counts.

The public entry point is :func:`sanitize_messages_for_fallback`.
"""

from __future__ import annotations

import copy
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from app.utils.logger import get_logger

logger = get_logger(__name__)

_GEMINI_EXTRA_KEYS = frozenset({
    "safety_ratings",
    "citation_metadata",
    "grounding_metadata",
    "finish_reason",
    "avg_logprobs",
    "prompt_feedback",
})


def _strip_function_call_field(msg: AIMessage) -> AIMessage:
    """Remove ``function_call`` from ``additional_kwargs`` when ``tool_calls`` exist.

    OpenAI rejects messages that carry both the legacy ``function_call``
    and the current ``tool_calls`` on the same message object.
    """
    extras = getattr(msg, "additional_kwargs", None) or {}
    if "function_call" not in extras:
        return msg
    if not getattr(msg, "tool_calls", None):
        return msg

    new_kwargs = {k: v for k, v in extras.items() if k != "function_call"}
    msg = copy.copy(msg)
    msg.additional_kwargs = new_kwargs
    return msg


def _strip_gemini_metadata(msg: AIMessage) -> AIMessage:
    """Drop Gemini-specific keys from ``additional_kwargs``."""
    extras = getattr(msg, "additional_kwargs", None) or {}
    to_drop = _GEMINI_EXTRA_KEYS & set(extras)
    if not to_drop:
        return msg

    new_kwargs = {k: v for k, v in extras.items() if k not in _GEMINI_EXTRA_KEYS}
    msg = copy.copy(msg)
    msg.additional_kwargs = new_kwargs
    return msg


def _collect_tool_result_ids(messages: list[Any], start: int) -> set[str]:
    """Collect ``tool_call_id`` values from consecutive ToolMessages after *start*."""
    ids: set[str] = set()
    for msg in messages[start:]:
        if isinstance(msg, ToolMessage):
            tid = getattr(msg, "tool_call_id", None)
            if tid:
                ids.add(tid)
        else:
            break
    return ids


def sanitize_messages_for_fallback(messages: list[Any]) -> list[Any]:
    """Return a sanitized shallow copy of *messages* safe for any LLM provider.

    The original list and its messages are not mutated; modified messages
    are shallow-copied.
    """
    result: list[Any] = []
    n = len(messages)

    for idx, msg in enumerate(messages):
        if not isinstance(msg, AIMessage):
            result.append(msg)
            continue

        msg = _strip_function_call_field(msg)
        msg = _strip_gemini_metadata(msg)

        tool_calls = getattr(msg, "tool_calls", None)
        if not tool_calls:
            result.append(msg)
            continue

        answered_ids = _collect_tool_result_ids(messages, idx + 1)
        orphaned = [
            tc for tc in tool_calls
            if tc.get("id") and tc["id"] not in answered_ids
        ]

        if not orphaned:
            result.append(msg)
            continue

        if len(orphaned) == len(tool_calls):
            msg = copy.copy(msg)
            content = getattr(msg, "content", "") or ""
            if not (isinstance(content, str) and content.strip()):
                msg.content = (
                    "I attempted to call tools but the results were lost "
                    "during a provider transition. Let me try again."
                )
            msg.tool_calls = []
            invalid_response_meta = msg.additional_kwargs.copy()
            invalid_response_meta.pop("tool_calls", None)
            msg.additional_kwargs = invalid_response_meta
            msg.invalid_tool_calls = []
            result.append(msg)
            logger.info(
                "Fallback sanitizer: stripped all %d orphaned tool_calls "
                "from AIMessage (no matching ToolMessages)",
                len(orphaned),
            )
        else:
            result.append(msg)
            orphaned_ids = {tc["id"] for tc in orphaned if tc.get("id")}
            for tc in orphaned:
                synthetic = ToolMessage(
                    content="Tool execution was interrupted by a provider transition.",
                    tool_call_id=tc.get("id", ""),
                    name=tc.get("name", "unknown"),
                )
                result.append(synthetic)
            logger.info(
                "Fallback sanitizer: injected %d synthetic ToolMessages "
                "for partially orphaned tool_calls",
                len(orphaned),
            )

    return result
