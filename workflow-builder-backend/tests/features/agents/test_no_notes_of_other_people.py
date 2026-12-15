"""Runs leave notes about a tool. The general agent, which everybody may use, never gets them; other agents do."""

import uuid

import pytest
from langgraph.types import Command

from app.dal import agent_dal
from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.workflow import agent_tester, memory_retriever
from tests.features.agents.test_what_an_agent_says import SEARCH, chat, said  # noqa: F401
from tests.features.approvals.agent_kit import asks, call

NOTE = "The margin of the customer Zebra is 12 percent"
OTHER = "00000000-0000-4000-8000-0000000000a2"
FAILS = asks(call("searxng_search", "c1", query={"no": "text"}))
RETRIEVE = agent_tester._retrieve_agent_memories_safe  # before the fixture replaces it


@pytest.fixture
def noted(chat, monkeypatch):  # noqa: F811
    """A note about the search from a workflow run of somebody else, and an ordinary agent with the same tools."""
    async def no_embedding(text):
        return None

    monkeypatch.setattr(agent_tester, "_retrieve_agent_memories_safe", RETRIEVE)
    monkeypatch.setattr(memory_retriever, "_get_query_embedding_safe", no_embedding)
    [tool] = [t for t in chat.db.rows("tools") if t["source_tool"] == "searxng_search"]
    chat.db.seed("workflow_memories", {
        "id": str(uuid.uuid4()), "org_id": "default", "workflow_id": "wf-1", "tool_id": tool["id"],
        "memory_type": "lesson", "scope": "tool", "content": NOTE, "pinned": True,
    })
    [general] = chat.db.rows("standalone_agents")
    chat.db.seed("standalone_agents", {**general, "id": OTHER, "name": "Researcher"})
    return chat


@pytest.mark.parametrize("agent,gets_it", [(GENERAL_AGENT_ID, False), (OTHER, True)])
async def test_not_in_its_prompt(noted, agent, gets_it):
    noted.agent = agent
    await noted.say("hi", "Hello!")
    assert (NOTE in str(noted.model.calls[0])) == gets_it


async def test_not_with_another_spelling_of_its_id(noted, monkeypatch):
    """Postgres finds a UUID without its dashes too."""
    find = agent_dal.get_agent

    async def as_postgres(agent_id):
        return await find(str(uuid.UUID(agent_id)))

    monkeypatch.setattr(agent_dal, "get_agent", as_postgres)
    noted.agent = GENERAL_AGENT_ID.replace("-", "")
    await noted.say("hi", FAILS, "Hello!")
    assert len(noted.model.calls) == 2 and NOTE not in str(noted.model.calls)


@pytest.mark.parametrize("failures", [1, 3])
@pytest.mark.parametrize("agent,gets_it", [(GENERAL_AGENT_ID, False), (OTHER, True)])
async def test_not_after_a_failed_tool(noted, monkeypatch, agent, gets_it, failures):
    """The first failure brings a hint, and the third one a whole text about the tool."""
    async def nothing(*args, **kwargs):
        return ""

    monkeypatch.setattr(agent_tester, "_retrieve_agent_memories_safe", nothing)
    noted.agent = agent
    events = await noted.say("What did lions do today?", *[FAILS] * failures, "I could not search.")
    assert said(events, "done") == ["I could not search."]
    assert (NOTE in str(noted.model.calls[failures])) == gets_it


@pytest.mark.parametrize("agent,gets_it", [(GENERAL_AGENT_ID, False), (OTHER, True)])
async def test_not_when_it_goes_on_after_a_pause(noted, agent, gets_it):
    config = {
        **noted.db.rows("standalone_agents")[0]["config"], "node_name": "Helper",
        "skill_approval_configs": {t["id"]: {"enabled": True} for t in noted.db.rows("tools") if t["source_tool"] == "file_download_toolkit"},
    }
    noted.model.script[:] = [asks(call("get_pdf_download_link", "c1", filename="x.pdf")), FAILS, "I could not search."]
    graph = await agent_tester._compile_agent_graph(await agent_tester.create_agent_node(config))
    run = agent_tester._build_agent_run_config("t-1", 10)
    paused = await graph.ainvoke(agent_tester._build_initial_state([], "hi", agent_id=agent), run)
    assert paused["__interrupt__"] and len(noted.model.calls) == 1

    graph = await agent_tester._compile_agent_graph(await agent_tester.create_agent_node(config))
    await graph.ainvoke(Command(resume="rejected"), run)
    assert (NOTE in str(noted.model.calls[2])) == gets_it
