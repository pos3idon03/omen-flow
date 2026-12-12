"""Which messages of a run are for the person who asked, and which are the app's own notes.

Agents and the app's inspectors read the notes ("[Plan]", "[Evaluation]"); a
channel never gets them. A note is known by the mark of its message, not by its
text: an agent may begin with a bracket too. A node that writes a message itself
makes it with ``note``, unless the person is to read it.

Whatever is written for a person out of stored messages (a reply, a question, an
approval, the history of a chat) takes it from ``said_by_agent``.
"""

import re
from typing import Any, Iterable

from langchain_core.messages import AIMessage

from app.utils.llm_content import extract_text_content

NOTE = "note"  # the "node_type" of a note
# In the place of an agent's reply. The text of an exception is never in one: it can hold a prompt, an address or a key.
FAILED = "This could not be finished because of an error. Please try again."
NOT_PLANNED = "This request could not be planned because of an error. Please try again."
CLOSING = "closing"  # the "node_type" of a text that ends the run: nobody sums it up
# To the app when there is no reply, and to a channel, which is never left without an answer.
NO_RESPONSE = "No response generated"
NOTHING_TO_SHOW = "Your request is done. There is no text to show."
AT_LIMIT = "Your request could not be finished: it reached its step limit."
_LIMIT = "limit"  # on the note of a node that may not work any more
_CONTEXT = re.compile(r"\[Knowledge Graph Context from '.*?'\]\n\n(.*)\n\n\[Original Query: .*\]", re.DOTALL)
_EVALUATORS = frozenset({"_evaluator", "_seq_evaluator"})  # the "agent" of theirs


def note(content: str, **marks: Any) -> AIMessage:
    return AIMessage(content=content, additional_kwargs={**marks, "node_type": NOTE})


def is_note(message: AIMessage) -> bool:
    marks = message.additional_kwargs or {}
    return marks.get("node_type") == NOTE or marks.get("agent") in _EVALUATORS


def limit_note(content: str, *, agent: str) -> AIMessage:
    """The note of a node that has reached its limit."""
    return note(content, agent=agent, **{_LIMIT: True})


def plain(content: Any) -> str:
    return extract_text_content(content).strip().strip("​").strip()


def said_by_agent(message: Any) -> str:
    """What an agent says in this message. Empty for a step on the way, a note of the app and any other message."""
    if not isinstance(message, AIMessage) or message.tool_calls or is_note(message):
        return ""
    return plain(message.content)


def last_agent_text(messages: Iterable[Any], *, with_questions: bool = False) -> str:
    """The last thing an agent said, as a rule without its questions. Empty when there is none."""
    for message in reversed(list(messages)):
        text = said_by_agent(message)
        if text and (with_questions or message.additional_kwargs.get("node_type") != "clarification"):
            return text
    return ""


def reply_in(messages: list[Any]) -> str:
    """The reply in what a node has said: its last text, or that it is at its limit. Empty when there is none."""
    if text := last_agent_text(messages, with_questions=True):
        return text
    at_limit = any(isinstance(m, AIMessage) and m.additional_kwargs.get(_LIMIT) for m in messages)
    return AT_LIMIT if at_limit else ""


# Retrieved content goes to the agents as a message of the user, with a line of the app before and after it.


def with_context(store: str, found: str, query: str) -> str:
    return f"[Knowledge Graph Context from '{store}']\n\n{found}\n\n[Original Query: {query}]"


def is_context(content: Any) -> bool:
    return isinstance(content, str) and _CONTEXT.fullmatch(content) is not None


def without_wrapper(content: str) -> str:
    """Retrieved content without the lines of the app. Any other text as it is."""
    match = _CONTEXT.fullmatch(content)
    return match.group(1) if match else content
