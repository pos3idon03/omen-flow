"""Vendor-agnostic helpers used across node implementations."""

import re
from collections.abc import Iterable
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from app.utils.llm_content import extract_text_content

_THINKING_MARK = re.compile(
    r"\{['\"]type['\"]:\s*['\"](?:thinking|reasoning)['\"],\s*['\"](?:thinking|reasoning)['\"]:\s*\w+\}",
)


def without_thinking_marks(text: str) -> str:
    """This text without the blocks of thinking that were written into it as text."""
    return _THINKING_MARK.sub("", text)


_UNKNOWN_TOOL = "unknown_tool"  # the mark of ``unknown_tool_answer``
_TOOL_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def unknown_tool_answer(call: dict[str, Any], tool_names: Iterable[str]) -> ToolMessage:
    """What a model is told when it has called a tool that it does not have.

    A name that cannot be one of a tool is not repeated: Gemini is told this as if by the user.
    """
    name = call.get("name") or ""
    which = f"tool '{name}'" if _TOOL_NAME.fullmatch(name) else "this tool"
    return ToolMessage(
        content=f"Error: {which} not found. Your tools are: {', '.join(tool_names) or 'none'}.",
        tool_call_id=call.get("id") or "", name=name, additional_kwargs={_UNKNOWN_TOOL: True},
    )


def is_unknown_tool_answer(message: ToolMessage) -> bool:
    """Known by its mark, as a tool can answer with the same text."""
    return bool(message.additional_kwargs.get(_UNKNOWN_TOOL))


def has_tool_calls(response: AIMessage) -> bool:
    """Return True if the AIMessage contains tool calls."""
    return bool(getattr(response, "tool_calls", None))


def extract_last_ai_text(messages: list) -> str:
    """Return the text content of the last AIMessage in *messages*."""
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            content = msg.content
            if isinstance(content, str) and content.strip():
                return content.strip()
    return "(no result)"


def joined_content(first: str | list, second: str | list) -> str | list:
    """The contents of two messages as one. An image stays one, as its address in the text is of no use to a model."""
    parts = []
    for content in filter(None, (first, second)):
        parts += content if isinstance(content, list) else [{"type": "text", "text": content}]
    if any(isinstance(part, dict) and part.get("type") != "text" for part in parts):
        return parts
    return f"{extract_text_content(first)}\n\n{extract_text_content(second)}"
