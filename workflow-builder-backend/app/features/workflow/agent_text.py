"""Which messages of a run are an agent's words, and which are the app's own notes.

Agents and the app's inspectors read the notes ("[Plan]", "[Evaluation]"); a
channel never gets them. A note is known by the mark of its message, not by its
text: an agent may begin with a bracket too.
"""

from typing import Any, Iterable

from langchain_core.messages import AIMessage

from app.utils.llm_content import extract_text_content

NOTE = "note"  # the "node_type" of a supervisor's notes
_EVALUATORS = frozenset({"_evaluator", "_seq_evaluator"})  # the "agent" of theirs


def is_note(message: AIMessage) -> bool:
    marks = message.additional_kwargs or {}
    return marks.get("node_type") == NOTE or marks.get("agent") in _EVALUATORS


def plain(content: Any) -> str:
    return extract_text_content(content).strip().strip("​").strip()


def last_agent_text(messages: Iterable[Any]) -> str:
    """The last thing an agent said, questions and steps on the way left out. Empty when there is none."""
    for message in reversed(list(messages)):
        if not isinstance(message, AIMessage) or message.tool_calls or is_note(message):
            continue
        if message.additional_kwargs.get("node_type") == "clarification":
            continue
        if text := plain(message.content):
            return text
    return ""
