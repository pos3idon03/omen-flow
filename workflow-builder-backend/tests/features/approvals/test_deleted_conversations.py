"""The stored state of a conversation goes with it, unless somebody or something still needs it."""

import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.features.workflow import deleted_conversations, pause_gate, thread_lock
from app.graph.state import WorkflowState
from tests.features.approvals.test_agent_approvals import SEND, USER, asks_then, chat, history  # noqa: F401

CHAT = "/agents/a-1/chat/t-1"


@pytest.fixture
def stored(agents):
    """The threads that the checkpoint store knows."""
    return lambda: {thread for thread, spaces in agents.storage.items() if any(spaces.values())}


async def test_a_deleted_agent_chat_leaves_nothing(chat, team, client, stored, history):
    team.says("Hello.")
    await chat()
    await pause_gate.set_documents("t-1", [])
    assert stored() == {"t-1", "documents-t-1"}
    assert (await client.delete(CHAT)).status_code == 204
    assert stored() == set() and history() == []


async def test_what_a_reviewer_may_still_answer_stays(chat, team, rows, client, stored, answer):
    asks_then(team)
    await chat()
    await client.delete(CHAT)
    assert "t-1" in stored() and len(rows("pending")) == 1
    await answer()
    assert team.ran == [SEND], "and the approved action runs, once"


async def test_a_run_at_work_keeps_its_state(chat, team, client, stored):
    team.says("Hello.")
    await chat()
    async with thread_lock.hold("t-1"):
        assert (await client.delete(CHAT)).status_code == 204
    assert stored() == {"t-1"}


async def test_a_question_to_the_user_ends_with_the_conversation(agents, fake_db, stored):
    async def ask(state):
        interrupt({"type": "input", "prompt": "Which one?", "notification_channel": "chat"})

    graph = StateGraph(WorkflowState).add_node("ask", ask).add_edge(START, "ask").add_edge("ask", END)
    await graph.compile(checkpointer=agents).ainvoke({"messages": []}, {"configurable": {"thread_id": "t-1"}})
    assert await pause_gate.waits("t-1")
    await deleted_conversations.forget("t-1")
    assert stored() == set()
    assert fake_db.rows("logger_activity")[-1]["event_type"] == "workflow_terminated", "Live Runs shows it no more"


@pytest.mark.parametrize("own", [True, False])
async def test_a_chat_takes_only_a_thread_of_its_owner_with_it(chat, team, client, stored, fake_db, own):
    team.says("Hello.")
    await chat()
    for row in fake_db.rows("conversation_owners"):
        row["user_id"] = USER if own else "somebody-else"
    fake_db.seed("chat_conversations", {"id": "c-1", "user_id": USER, "title": "x", "thread_id": "t-1"})
    assert (await client.delete("/chat/conversations/c-1")).status_code == 204
    assert stored() == (set() if own else {"t-1"})
