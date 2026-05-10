"""Vendor-agnostic helpers used across node implementations."""

from langchain_core.messages import AIMessage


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
