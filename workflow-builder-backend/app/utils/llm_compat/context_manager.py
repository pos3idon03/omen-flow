"""Context window management for long conversations.

When the message list grows beyond a configurable threshold the oldest
messages (excluding the first user query and the most recent tail) are
summarised into a single ``SystemMessage``.  This keeps the conversation
within the LLM's context window while preserving essential context.

A token-estimate pre-check aggressively truncates tool results and
intermediate messages when the payload is very large, avoiding the
scenario where the summarization LLM call itself times out.
"""

from __future__ import annotations

import asyncio
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)

MAX_CONTEXT_MESSAGES = 50
SUMMARIZE_THRESHOLD = 40
KEEP_RECENT = 20

_CHARS_PER_TOKEN_ESTIMATE = 4
_PRE_TRUNCATE_TOKEN_THRESHOLD = 200_000
_TOOL_RESULT_TRUNCATE_CHARS = 4000
_SUMMARIZATION_TIMEOUT_SECONDS = 30


def _estimate_tokens(messages: list) -> int:
    """Rough token count based on character length (1 token ~ 4 chars)."""
    total_chars = 0
    for msg in messages:
        content = getattr(msg, "content", "")
        if isinstance(content, str):
            total_chars += len(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, str):
                    total_chars += len(block)
                elif isinstance(block, dict):
                    total_chars += len(block.get("text", ""))
    return total_chars // _CHARS_PER_TOKEN_ESTIMATE


def _aggressive_truncate(messages: list) -> list:
    """Truncate tool results and long intermediate messages to reduce payload.

    Applied as a pre-processing step before summarization when the total
    token estimate exceeds ``_PRE_TRUNCATE_TOKEN_THRESHOLD``.
    """
    truncated: list = []
    for msg in messages:
        if isinstance(msg, ToolMessage):
            content = getattr(msg, "content", "") or ""
            if isinstance(content, str) and len(content) > _TOOL_RESULT_TRUNCATE_CHARS:
                msg = ToolMessage(
                    content=content[:_TOOL_RESULT_TRUNCATE_CHARS] + "\n... [truncated for context management]",
                    tool_call_id=getattr(msg, "tool_call_id", ""),
                    name=getattr(msg, "name", ""),
                )
        elif isinstance(msg, AIMessage):
            content = getattr(msg, "content", "") or ""
            if isinstance(content, str) and len(content) > _TOOL_RESULT_TRUNCATE_CHARS * 2:
                msg = AIMessage(
                    content=content[:_TOOL_RESULT_TRUNCATE_CHARS * 2] + "\n... [truncated]",
                )
        truncated.append(msg)
    return truncated


def _drop_oldest_fallback(
    messages: list,
    keep_recent: int,
) -> list:
    """Emergency fallback: drop oldest messages instead of summarizing.

    Preserves the first message and the last ``keep_recent`` messages,
    inserting a notice about dropped content.
    """
    if len(messages) <= keep_recent + 1:
        return messages
    first_msg = messages[0]
    recent = messages[-keep_recent:]
    dropped_count = len(messages) - keep_recent - 1
    notice = SystemMessage(
        content=f"[{dropped_count} older messages dropped due to context size limits]",
    )
    return [first_msg, notice] + recent


async def manage_context(
    messages: list,
    llm: Any,
    *,
    max_messages: int = MAX_CONTEXT_MESSAGES,
    keep_recent: int = KEEP_RECENT,
) -> list:
    """Summarize older messages when the conversation exceeds the threshold.

    Keeps the first message (original user query) and the last
    ``keep_recent`` messages, summarizing everything in between into a
    single ``SystemMessage``.

    If the message count is within limits, returns the list unchanged.

    When the total token estimate is very high, aggressively truncates
    tool results before attempting summarization.  A timeout wrapper
    prevents the summarization call from blocking indefinitely; on
    timeout, falls back to simply dropping oldest messages.
    """
    if len(messages) <= max_messages:
        return messages

    token_estimate = _estimate_tokens(messages)
    if token_estimate > _PRE_TRUNCATE_TOKEN_THRESHOLD:
        logger.info(
            "Context token estimate ~%dk exceeds threshold ~%dk — "
            "aggressively truncating before summarization",
            token_estimate // 1000,
            _PRE_TRUNCATE_TOKEN_THRESHOLD // 1000,
        )
        messages = _aggressive_truncate(messages)

    first_msg = messages[0]
    middle = messages[1:-keep_recent]
    recent = messages[-keep_recent:]

    if not middle:
        return messages

    summary_text = await _summarize_with_timeout(middle, llm)
    if not summary_text:
        logger.warning(
            "Summarization produced no output — falling back to dropping %d oldest messages",
            len(middle),
        )
        return _drop_oldest_fallback(messages, keep_recent)

    summary_msg = SystemMessage(
        content=(
            f"[Conversation Summary — {len(middle)} messages condensed]\n"
            f"{summary_text}"
        ),
    )

    result = [first_msg, summary_msg] + recent
    logger.info(
        "Context managed: %d messages → %d (summarized %d middle messages)",
        len(messages), len(result), len(middle),
    )
    return result


async def _summarize_with_timeout(messages: list, llm: Any) -> str:
    """Run summarization with a timeout; return empty string on failure."""
    try:
        return await asyncio.wait_for(
            _summarize_messages(messages, llm),
            timeout=_SUMMARIZATION_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "Context summarization timed out after %ds",
            _SUMMARIZATION_TIMEOUT_SECONDS,
        )
        return ""
    except Exception as e:
        logger.warning("Context summarization failed: %s", type(e).__name__)
        return ""


async def _summarize_messages(messages: list, llm: Any) -> str:
    """Produce a concise summary of a block of messages."""
    text_parts: list[str] = []
    for msg in messages:
        role = "User" if isinstance(msg, HumanMessage) else (
            "Assistant" if isinstance(msg, AIMessage) else "System"
        )
        content = extract_text_content(msg.content)
        if content.strip():
            text_parts.append(f"{role}: {content[:500]}")

    if not text_parts:
        return ""

    conversation_block = "\n".join(text_parts[-30:])

    summary_prompt = [
        SystemMessage(content=(
            "Summarize the following conversation excerpt into a concise paragraph. "
            "Preserve key facts, decisions, tool results, and action items. "
            "Be factual and specific. Omit greetings and filler."
        )),
        HumanMessage(content=conversation_block),
    ]

    try:
        # Without the callbacks of the run: an agent's chat shows every answer that they report.
        # A model with tools bound takes them all the same, so agents give the one without.
        result = await llm.ainvoke(summary_prompt, config={"callbacks": []})
        content = extract_text_content(result.content)
        return content.strip()
    except Exception as e:
        logger.warning("Context summarization failed: %s", type(e).__name__)
        return ""
