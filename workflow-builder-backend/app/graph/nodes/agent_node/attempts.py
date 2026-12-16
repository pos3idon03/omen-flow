"""What the messages of an attempt tell: which tools it called, and which check sent the agent back to its task."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.utils.tool_outcome import is_unknown_tool_answer


def second_attempt(kind: str, text: str) -> HumanMessage:
    """What sends an agent back to its task. ``kind`` is which check did it, see ``retries_in``."""
    return HumanMessage(content=text, additional_kwargs={"retry": kind})


def retries_in(transcript: list[Any], kind: str) -> int:
    """How often this check has already sent the agent back, so that a pause gives no further attempts."""
    return sum(isinstance(m, HumanMessage) and m.additional_kwargs.get("retry") == kind for m in transcript)


def tools_called(messages: list[Any]) -> list[str]:
    """The names of the tools that the agent called, each once, also when the call failed. Not those that it made up."""
    made_up = {m.tool_call_id for m in messages if isinstance(m, ToolMessage) and is_unknown_tool_answer(m)}
    calls = (call for m in messages if isinstance(m, AIMessage) for call in m.tool_calls or [] if call.get("id") not in made_up)
    return list(dict.fromkeys(name for call in calls if (name := call.get("name", ""))))
