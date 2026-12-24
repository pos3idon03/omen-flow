"""What the server keeps of a conversation with the agent planner: each request, the choice of tools and the prompts.

``metadata.type`` says what a message of the planner is: ``tool_selection`` (with all that its event had),
``result`` (with the analysis and the tools), ``error`` or ``stopped``. Older messages have none. ``run_id`` is
the run that made it, and ``taken_by`` of a choice the run that writes the prompt with the chosen tools.

The workflow planner keeps its conversations the same way, without a choice of tools: it gives its own ``dal``.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from typing import Any

from app.dal.agent_planner_dal import PlannerDal, agent_planner
from app.features.agents import planning_runs
from app.features.agents.planning_runs import meta
from app.utils.errors import ChoiceNotOpenError, ConversationNotFoundError, RequestBeingStartedError, ThreadBusyError
from app.utils.logger import get_logger

logger = get_logger(__name__)

SELECTION, RESULT, ERROR, STOPPED = "tool_selection", "result", "error", "stopped"
_OF_A_SELECTION = ("message", "planner_analysis", "recommended_tools", "recommended_artifacts", "analysis")
_OF_A_RESULT = ("analysis", "recommended_tools", "recommended_artifacts", "selected_tool_names")
NO_ANSWER = "error"  # the message_type of an end without a result. It is no part of what the planner reads


def _newest_request(messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((m for m in reversed(messages) if m["role"] == "user"), None)


def _selection(messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The choice of tools that the newest request came to, unless a prompt was written since."""
    for message in reversed(messages):
        if message["role"] == "user" or meta(message).get("type") == RESULT:
            return None
        if meta(message).get("type") == SELECTION:
            return message
    return None


def _waits_for(messages: list[dict[str, Any]], conversation_id: str) -> tuple[str, Any] | None:
    """The run that the conversation waits for, and since when. None when the newest one has told what came of it."""
    choice, request = _selection(messages), _newest_request(messages)
    run_id, since = (meta(choice).get("taken_by"), meta(choice).get("taken_at")) if choice else (
        (meta(request).get("run_id"), request.get("created_at")) if request else (None, None)
    )
    if not isinstance(run_id, str) or planning_runs.result_of(messages, conversation_id, run_id):
        return None
    return run_id, since


def open_selection(messages: list[dict[str, Any]], conversation_id: str) -> dict[str, Any] | None:
    """The fields of the ``awaiting_tool_selection`` event while its choice is open: also after a run that failed with it."""
    choice = _selection(messages)
    if not choice or _waits_for(messages, conversation_id):
        return None
    return {key: meta(choice).get(key) for key in _OF_A_SELECTION}


@asynccontextmanager
async def asked(
    run_id: str, user_id: str, conversation_id: str | None, intent: str, chosen: list[str] | None,
    *, dal: PlannerDal = agent_planner, more: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """Keep the request, or the ``chosen`` tools, and queue the run inside. Yields the id of the conversation.

    Without one it is made, with these ``more`` columns. When the run is not queued, everything is as it was.
    """
    messages: list[dict[str, Any]] = []
    if conversation_id:
        if not await dal.get_conversation(conversation_id, user_id):
            raise ConversationNotFoundError()
        messages = await dal.list_messages(conversation_id)
        waits = _waits_for(messages, conversation_id)
        if waits and await planning_runs.belongs_to(waits[0], conversation_id) and await planning_runs.is_at_work(waits[0]):
            raise ChoiceNotOpenError() if chosen is not None else ThreadBusyError()
    choice = _selection(messages)
    if chosen is not None and not (choice and open_selection(messages, conversation_id or "")):
        raise ChoiceNotOpenError()

    made = None
    if not conversation_id:
        made = await dal.create_conversation({"title": intent.strip()[:60] or "New Planner Chat", "user_id": user_id, **(more or {})})
        conversation_id = made["id"]
    row = None
    try:
        await planning_runs.expect(conversation_id, run_id)
        if chosen is None:
            row = await dal.save_message({
                "conversation_id": conversation_id, "role": "user", "content": intent, "message_type": "message",
                "metadata": {"run_id": run_id},
            })
        elif not await planning_runs.take(dal, choice, run_id, selected_tool_names=chosen):
            raise ChoiceNotOpenError()
        yield conversation_id
    except RequestBeingStartedError:  # nobody knows whether it was queued. ``settled`` ends it if it was not
        raise
    except Exception:
        await _undo(run_id, user_id, conversation_id, made, row, choice if chosen is not None else None, dal)
        raise


async def _undo(
    run_id: str, user_id: str, conversation_id: str, made: dict[str, Any] | None, row: dict[str, Any] | None,
    choice: dict[str, Any] | None, dal: PlannerDal,
) -> None:
    """A failure is only logged: ``settled`` ends what is left then."""
    try:
        if made:
            await dal.delete_conversation(conversation_id, user_id)
        elif row:
            await dal.delete_message(row["id"], conversation_id)
        elif choice:
            await planning_runs.give_back(dal, choice, run_id)
    except Exception as exc:
        logger.error("What was not queued not taken back: run=%s error=%s", run_id, type(exc).__name__)


async def request_of(run_id: str, conversation_id: str) -> dict[str, Any] | None:
    """What ``plan_agent`` needs for this run. None when its request was taken back or deleted."""
    messages = await agent_planner.list_messages(conversation_id)
    said = [m for m in messages if m["message_type"] != NO_ANSWER]
    request = _newest_request(messages)
    found = {
        "intent": request["content"] if request else "",
        "conversation_history": [{"role": m["role"], "content": m["content"]} for m in said],
    }
    if request and meta(request).get("run_id") == run_id:
        return found
    choice = _selection(messages)
    if request and choice and meta(choice).get("taken_by") == run_id:
        chosen = {key: meta(choice).get(key) for key in ("planner_analysis", "selected_tool_names")}
        return found | chosen
    return None


async def save_result(
    run_id: str, conversation_id: str, event: dict[str, Any], *, dal: PlannerDal = agent_planner,
) -> bool:
    """Save what an event says, if it is a result. False when the run has another one already."""
    save = partial(planning_runs.save_result, dal, conversation_id, run_id, role="assistant")
    kind = event.get("type")
    if kind == "awaiting_tool_selection":
        kept = {key: event.get(key) for key in _OF_A_SELECTION}
        return await save(
            content=event["message"], message_type="message", metadata={"type": SELECTION, "run_id": run_id, **kept},
        )
    if kind == "result":
        kept = {key: event[key] for key in _OF_A_RESULT if key in event}
        return await save(content=event["content"], message_type="message", metadata={"type": RESULT, "run_id": run_id, **kept})
    if kind in ("error", "terminated"):
        messages = await dal.list_messages(conversation_id)
        if planning_runs.result_of(messages, conversation_id, run_id):
            return False
        waits = _waits_for(messages, conversation_id)
        if not waits or waits[0] != run_id:  # the person has gone on, and nothing waits for this
            return True
        return await save(
            content=event.get("content") or event.get("message") or "", message_type=NO_ANSWER,
            metadata={"type": STOPPED if kind == "terminated" else ERROR, "run_id": run_id},
        )
    return True


async def settled(conversation_id: str, *, dal: PlannerDal = agent_planner) -> list[dict[str, Any]]:
    """The messages, after a run that was lost has got its end. Never raises for that."""
    messages = await dal.list_messages(conversation_id)
    try:
        waits = _waits_for(messages, conversation_id)
        if waits and await planning_runs.end_lost(
            dal, conversation_id, *waits, partial(save_result, waits[0], conversation_id, dal=dal),
        ):
            return await dal.list_messages(conversation_id)
    except Exception as exc:
        logger.error("Planner not checked: conversation=%s error=%s", conversation_id, type(exc).__name__)
    return messages
