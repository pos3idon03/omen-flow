"""What the server keeps of a conversation with the workflow planner. The rest is as with the agent planner."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from typing import Any

from app.dal.agent_planner_dal import workflow_planner as dal
from app.features.agents import agent_planner_turns, planning_runs
from app.features.agents.agent_planner_turns import NO_ANSWER
from app.features.agents.planning_runs import meta
from app.utils.errors import TooManyPlanningsError

PROPOSAL = "proposal"  # the message_type of a plan that can be imported, and its key in the metadata

MAX_RUNNING = 2  # runs of one person at a time. The sentence of ``TooManyPlanningsError`` says it too
_NEWEST = 200  # conversations in which they are looked for

settled = partial(agent_planner_turns.settled, dal=dal)
save_end = partial(agent_planner_turns.save_result, dal=dal)  # of a run that failed or was stopped


@asynccontextmanager
async def asked(run_id: str, user_id: str, conversation_id: str | None, intent: str) -> AsyncIterator[str]:
    """See ``agent_planner_turns.asked``. ``TooManyPlanningsError`` leaves everything as it was."""
    async with agent_planner_turns.asked(run_id, user_id, conversation_id, intent, None, dal=dal) as conversation_id:
        # shortcut: requests that arrive in the same moment do not see each other. Count in Redis if that is ever used to get more.
        newest = await dal.list_conversations(user_id, limit=_NEWEST)
        if len(await planning_runs.running([row["id"] for row in newest])) >= MAX_RUNNING:
            raise TooManyPlanningsError()
        yield conversation_id


async def request_of(run_id: str, conversation_id: str) -> dict[str, Any] | None:
    """What ``planner.plan_workflow`` needs for this run. None when its message was taken back or deleted."""
    messages = [m for m in await dal.list_messages(conversation_id) if m["message_type"] != NO_ANSWER]
    at = next((n for n in reversed(range(len(messages))) if messages[n]["role"] == "user"), None)
    if at is None or meta(messages[at]).get("run_id") != run_id:
        return None
    proposals = [meta(m)[PROPOSAL] for m in messages if m["message_type"] == PROPOSAL]
    return {
        "message": messages[at]["content"],
        "history": [{"role": m["role"], "content": m["content"]} for m in messages[:at]],
        "plan": proposals[-1]["plan"] if proposals else None,
    }


async def save_answer(run_id: str, conversation_id: str, answer: dict[str, Any]) -> dict[str, Any] | None:
    """Keep what the planner said, and return the row. None when the conversation is deleted."""
    await planning_runs.save_result(
        dal, conversation_id, run_id, role="assistant", content=answer["content"], message_type=answer["message_type"],
        metadata={"run_id": run_id, **answer["metadata"]},
    )
    return await dal.get_message(planning_runs.result_id(conversation_id, run_id), conversation_id)
