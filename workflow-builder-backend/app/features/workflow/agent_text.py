"""Which messages of a run are for the person who asked, and which are the app's own notes.

Agents and the app's inspectors read the notes ("[Plan]", "[Evaluation]"); a
channel never gets them. A note is known by the mark of its message, not by its
text: an agent may begin with a bracket too. A node that writes a message itself
makes it with ``note``, unless the person is to read it.
"""

from typing import Any, Iterable

from langchain_core.messages import AIMessage

from app.utils.llm_content import extract_text_content

NOTE = "note"  # the "node_type" of a note
# In the place of an agent's reply. The text of an exception is never in one: it can hold a prompt, an address or a key.
FAILED = "This could not be finished because of an error. Please try again."
NOT_PLANNED = "This request could not be planned because of an error. Please try again."
_EVALUATORS = frozenset({"_evaluator", "_seq_evaluator"})  # the "agent" of theirs


def note(content: str, **marks: Any) -> AIMessage:
    return AIMessage(content=content, additional_kwargs={**marks, "node_type": NOTE})


def is_note(message: AIMessage) -> bool:
    marks = message.additional_kwargs or {}
    return marks.get("node_type") == NOTE or marks.get("agent") in _EVALUATORS


def plain(content: Any) -> str:
    return extract_text_content(content).strip().strip("​").strip()


def last_agent_text(messages: Iterable[Any], *, with_questions: bool = False) -> str:
    """The last thing an agent said, steps on the way and (as a rule) questions left out. Empty when there is none."""
    for message in reversed(list(messages)):
        if not isinstance(message, AIMessage) or message.tool_calls or is_note(message):
            continue
        if not with_questions and message.additional_kwargs.get("node_type") == "clarification":
            continue
        if text := plain(message.content):
            return text
    return ""
