"""The app runs every tool itself, so each works with any model. An agent that still names one that is gone works without it."""

import logging

import pytest
from langchain_core.messages import HumanMessage

from app.features.agents.tool_catalogue import _categorize_tool
from app.features.simulator.mock_tool_provider import create_mock_tool
from app.features.tools import tool_manager, tool_seeder
from app.features.workflow.tool_relevance import score_tool_relevance
from app.graph.nodes.agent_node import factory, llm_setup
from app.utils.tool_classifier import is_read_tool
from tests.features.approvals.agent_kit import IN_APP, Team, agent_config, in_agent_node

GONE = ["google_search", "never_known"]
ID = "11111111-1111-4111-8111-111111111111"


async def load(source, tool_type="langchain"):
    return await tool_manager._load_tool_from_config({"source_tool": source, "tool_type": tool_type}, user_id="")


@pytest.mark.parametrize("tool_type", ["library", "langchain", "mcp"])
async def test_the_source_decides_what_is_loaded(tool_type):
    assert (await load("crawl4ai", tool_type)).name == "read_web_pages"


async def test_a_simulation_gets_a_mock_that_takes_the_same():
    real = await load("crawl4ai")
    mock = create_mock_tool(real, "crawl4ai")
    assert mock.name == "read_web_pages" and mock.args == real.args
    assert "Mock" in await mock.ainvoke({"urls": ["https://a.example"], "query": "x"})


def test_the_planner_finds_the_page_reader():
    assert tool_seeder.BUILTIN_BY_SOURCE["crawl4ai"]["name"] == "Web Page Reader" and _categorize_tool("crawl4ai") == "search"
    assert is_read_tool("read_web_pages"), "a call of it is no action that must not be repeated"
    for task in ("Search for news about x", "Summarise this web page", "Read the articles"):
        assert score_tool_relevance(task, [{"source_tool": "crawl4ai"}]) == {"crawl4ai"}


# -- built-in tools that are gone ----------------------------------------------------------------------------------------------


def named(how, source, fake_db):
    """A tool as an agent can name it: its id, with the row or without it, or all of it."""
    row = {"id": "g", "name": "Old Tool", "source_tool": source, "tool_type": "library", "url": "", "instructions": "OLD"}
    if how == "row":
        fake_db.seed("tools", row)
    return {"id": "g", "row": "g", "inline": row, "inline without a type": {"id": "g", "source_tool": source}}[how]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
@pytest.mark.parametrize("how", ["id", "row", "inline", "inline without a type"])
@pytest.mark.parametrize("source", GONE)
async def test_an_agent_works_without_a_tool_that_is_gone(fake_db, monkeypatch, caplog, source, how, mode):
    team = Team()
    team.install(monkeypatch)
    in_agent_node(monkeypatch, load_tools_and_instructions=llm_setup.load_tools_and_instructions)
    team.says("Hello.")
    with caplog.at_level(logging.WARNING):
        node = await factory.create_agent_node(agent_config(
            mode, skills=[named(how, source, fake_db)], skill_approval_configs={"g": IN_APP}, node_name="Writer",
            deep_agent_config={"interrupt_tools": ["g", source]}, _workflow_id="wf-1",
        ))
        result = await node({"messages": [HumanMessage(content="go")], "workflow_id": "wf-1", "thread_id": "t-1"})
    assert result["messages"][-1].content == "Hello." and result["actions"] == ["Writer:success"]
    assert "Old Tool" not in str(team.model.seen) and "OLD" not in str(team.model.seen)
    assert f"node 'Writer': tool {'g' if how == 'id' else source} no longer exists" in caplog.text


@pytest.mark.parametrize("tool_type", ["library", "langchain", "mcp"])
async def test_a_server_with_an_address_is_not_taken_for_one(tool_type):
    server = {"id": "s", "source_tool": "google_search", "url": "https://mcp.example", "tool_type": tool_type}
    assert await tool_manager._resolve_tool_refs([server]) == [server]


async def test_an_agent_does_not_begin_when_its_only_server_is_down(fake_db, monkeypatch):
    """One that somebody added by its address. A tool without any address is no server that can be down, see below."""
    async def down(_cfg, **_):
        return None

    team = Team()
    team.install(monkeypatch)
    in_agent_node(monkeypatch, load_tools_and_instructions=llm_setup.load_tools_and_instructions)
    monkeypatch.setattr(tool_manager.mcp, "load_mcp_tool", down)
    server = {"id": "s", "name": "Our customers", "url": "https://mcp.example/mcp"}
    node = await factory.create_agent_node(agent_config(skills=[server], skill_approval_configs={}))
    result = await node({"messages": [HumanMessage(content="go")], "workflow_id": "wf-1", "thread_id": "t-1"})
    said = result["messages"][-1].content
    assert "failed to load: Our customers." in said and "mcp.example" not in said and team.model.seen == []


@pytest.mark.parametrize("broken", [{"source_tool": ["x"]}, {"source_tool": 5}, {"source_tool": "google_search", "url": 5}, {"url": {}}])
async def test_a_tool_that_is_written_wrongly_does_not_break_the_agent(fake_db, monkeypatch, broken):
    team = Team()
    team.install(monkeypatch)
    in_agent_node(monkeypatch, load_tools_and_instructions=llm_setup.load_tools_and_instructions)
    team.says("Hello.")
    node = await factory.create_agent_node(agent_config(skills=[{"id": "b", "name": "B", **broken}], skill_approval_configs={}))
    result = await node({"messages": [HumanMessage(content="go")], "workflow_id": "wf-1", "thread_id": "t-1"})
    assert result["messages"][-1].content == "Hello."


@pytest.mark.parametrize("source", GONE)
async def test_settings_that_guard_one_can_be_saved(client, fake_db, source):
    fake_db.seed("workflows", {"id": ID, "name": "W"})
    config = {
        "skills": ["g", {"id": "x", "source_tool": source}], "deep_agent_config": {"interrupt_tools": ["g", source]},
        "skill_approval_configs": {"g": {"enabled": True}, "x": {"enabled": True}, source: {"enabled": True}},
    }
    for path, body in (
        ("/agents", {"name": "A", "config": config}),
        (f"/workflows/{ID}/nodes", {"node_type": "agent", "name": "A", "config": config}),
    ):
        assert (await client.post(path, json=body)).status_code == 201


async def test_a_row_of_the_old_type_does_not_break_the_list(client, fake_db):
    fake_db.seed("tools", {"id": ID, "name": "Old Tool", "source_tool": "url_context", "tool_type": "library"})
    response = await client.get("/tools")
    assert response.status_code == 200 and [t["tool_type"] for t in response.json()["tools"]] == ["langchain"]
