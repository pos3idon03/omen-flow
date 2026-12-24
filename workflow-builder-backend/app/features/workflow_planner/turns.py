"""What the server keeps of a conversation with the workflow planner. The rest is as with the agent planner."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from typing import Any

from app.dal import workflow_dal
from app.dal.agent_planner_dal import workflow_planner as dal
from app.features.agents import agent_planner_turns, planning_runs
from app.features.agents.agent_planner_turns import NO_ANSWER
from app.features.agents.planning_runs import meta
from app.utils.errors import NoSuchWorkflowError, NotAboutThisWorkflowError, TooManyPlanningsError

PROPOSAL = "proposal"  # the message_type of a plan that can be imported, and its key in the metadata
CHANGES = "changes"  # the same for changes of a saved workflow
TO_COPY = "to_copy"  # these as the model wrote them, from which ``changed_copy`` makes them again. The page does not get it

MAX_RUNNING = 2  # runs of one person at a time. The sentence of ``TooManyPlanningsError`` says it too
_NEWEST = 200  # conversations in which they are looked for

save_end = partial(agent_planner_turns.save_result, dal=dal)  # of a run that failed or was stopped


@asynccontextmanager
async def asked(
    run_id: str, user_id: str, conversation_id: str | None, intent: str, workflow_id: str | None = None,
) -> AsyncIterator[str]:
    """See ``agent_planner_turns.asked``. ``TooManyPlanningsError`` leaves everything as it was.

    ``workflow_id`` is the saved workflow that a new conversation is about. An old one stays with its own.
    """
    if workflow_id and conversation_id:
        about = await dal.get_conversation(conversation_id, user_id)
        if about and about.get("workflow_id") != workflow_id:
            raise NotAboutThisWorkflowError()
    elif workflow_id and not await workflow_dal.get_workflow(workflow_id):
        raise NoSuchWorkflowError()
    more = {"workflow_id": workflow_id} if workflow_id else None
    async with agent_planner_turns.asked(run_id, user_id, conversation_id, intent, None, dal=dal, more=more) as conversation_id:
        # shortcut: requests that arrive in the same moment do not see each other. Count in Redis if that is ever used to get more.
        newest = await dal.list_conversations(user_id, limit=_NEWEST)
        if len(await planning_runs.running([row["id"] for row in newest])) >= MAX_RUNNING:
            raise TooManyPlanningsError()
        yield conversation_id


async def request_of(run_id: str, conversation_id: str) -> dict[str, Any] | None:
    """What ``planner.plan_workflow`` needs for this run, or ``plan_changes`` for one with a ``workflow_id``. None when its message was taken back or deleted."""
    messages = [m for m in await dal.list_messages(conversation_id) if m["message_type"] != NO_ANSWER]
    at = next((n for n in reversed(range(len(messages))) if messages[n]["role"] == "user"), None)
    if at is None or meta(messages[at]).get("run_id") != run_id:
        return None
    said = {
        "message": messages[at]["content"],
        "history": [{"role": m["role"], "content": m["content"]} for m in messages[:at]],
    }
    if workflow_id := await dal.workflow_of(conversation_id):
        changes = [meta(m)[CHANGES] for m in messages if m["message_type"] == CHANGES]
        return {**said, "last": changes[-1]["items"] if changes else [], "workflow_id": workflow_id}
    proposals = [meta(m)[PROPOSAL] for m in messages if m["message_type"] == PROPOSAL]
    return {**said, "plan": proposals[-1]["plan"] if proposals else None}


async def settled(conversation_id: str) -> list[dict[str, Any]]:
    """The messages for the page. See ``agent_planner_turns.settled``."""
    return [_for_the_page(row) for row in await agent_planner_turns.settled(conversation_id, dal=dal)]


def _for_the_page(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "metadata": {key: value for key, value in meta(row).items() if key != TO_COPY}}


async def save_answer(run_id: str, conversation_id: str, answer: dict[str, Any]) -> dict[str, Any] | None:
    """Keep what the planner said, and return the row. None when the conversation is deleted."""
    await planning_runs.save_result(
        dal, conversation_id, run_id, role="assistant", content=answer["content"], message_type=answer["message_type"],
        metadata={"run_id": run_id, **answer["metadata"]},
    )
    saved = await dal.get_message(planning_runs.result_id(conversation_id, run_id), conversation_id)
    return _for_the_page(saved) if saved else None
