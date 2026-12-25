"""An app that an admin has added is as protected in agents and test areas as one that we have checked."""

import json

import pytest
from openinference.instrumentation import get_attributes_from_context

from app.dal import llm_dal
from app.features.llm_compare import llm_compare_manager
from app.features.tools import tool_instructions, tool_playground
from app.features.tools.connected_apps import composio
from app.features.tools.loaders.composio import load_connected_app
from app.features.tracing import tracing_integration
from app.features.workflow import agent_tester, pause_gate, workflow_executor
from app.graph.nodes.agent_node.llm_setup import load_tools_and_instructions
from app.graph.state import IN_APP
from tests.features.approvals.agent_kit import agent_config, asks, call, in_agent_node, one_agent
from tests.features.tools.composio_server import CREATE_PAGE, READ_PAGE, SEARCH_PAGES, action
from tests.features.tools.connected_gmail import ADMIN, ANN, NOTION, connect, notion, server  # noqa: F401  fixtures

READ, CREATE = "notion_read_page", "notion_create_page"
SEARCH = "notion_search_pages_execute"  # Composio does not say that it only reads, so its name must not either
READS, CREATES = asks(call(READ, "c0", page="p")), asks(call(CREATE, "c1", title="Hi"))
OFF = {"enabled": False, "notification_channel": "chat"}


def with_notion(mode: str = "solo", **approvals) -> dict:
    return agent_config(mode, skills=[NOTION], skill_approval_configs=approvals and {NOTION: approvals})


@pytest.fixture
def private(monkeypatch):
    """Whether the trace was private, for each action that ran."""
    seen, execute = [], composio.execute

    async def watched(*args, **kwargs):
        seen.append("private" in str(dict(get_attributes_from_context())))
        return await execute(*args, **kwargs)

    monkeypatch.setattr(tracing_integration, "_tracing_enabled", True)
    monkeypatch.setattr(composio, "execute", watched)
    return seen


@pytest.fixture
async def chat(notion, client, as_role, agents, fake_db, monkeypatch):  # noqa: F811
    await connect(client, as_role, notion, ANN, "ann@example.com", app="notion")
    in_agent_node(monkeypatch, load_tools_and_instructions=load_tools_and_instructions)

    async def say(text: str = "go", who: str = ANN, is_admin: bool = False, config: dict | None = None) -> str:
        if config:
            fake_db.rows("standalone_agents")[0]["config"] = config
        pauses = await pause_gate.open_pauses("t-1")
        app = pause_gate.AppAnswer(interrupt_id=pauses[0].id, is_admin=is_admin) if pauses else pause_gate.AppAnswer()
        say.events = [event async for event in agent_tester.run_standalone_agent_stream(
            "a-1", text, "t-1", requester_user_id=who, app=app, channel_type=IN_APP,
        )]
        return say.events[-1]["type"]

    return say


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
@pytest.mark.parametrize("name, slug", [(CREATE, CREATE_PAGE), (SEARCH, SEARCH_PAGES)], ids=["changes", "no hint"])
async def test_it_always_asks_also_when_a_builder_has_turned_that_off(chat, team, notion, private, mode, name, slug):  # noqa: F811
    team.says(READS, asks(call(name, "c1", **({"title": "Hi"} if name == CREATE else {"words": "Hi"}))), "Done.")
    assert await chat(config=with_notion(mode, **OFF)) == "interrupt", chat.events
    assert [done["slug"] for done in notion.executed] == [READ_PAGE]
    assert "ca_" not in json.dumps(chat.events[-1], default=str)
    assert await chat("approved") == "done", chat.events
    assert [(done["slug"], done["mail"]) for done in notion.executed[1:]] == [(slug, "ann@example.com")]
    assert private == [True, True]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
@pytest.mark.parametrize("turned", [False, True])
async def test_an_action_does_not_run_unasked_under_the_name_of_one_that_reads(chat, team, notion, client, as_role, mode, turned):  # noqa: F811
    """NOTION_QUERY may change something, so agents call it "..._execute". There is also an action of that name, which reads."""
    slugs = ["NOTION_QUERY", "NOTION_QUERY_EXECUTE"]
    notion.tools["notion"] = [action(slugs[0], words={}), action(slugs[1], "readOnlyHint", words={})]
    as_role("Admin", ADMIN)
    response = await client.put("/connected-apps/notion", json={"actions": slugs[::-1] if turned else slugs})
    assert response.status_code == 204
    names = {tool.metadata["connected_app"]: tool.name for tool in await load_connected_app({"id": NOTION}, user_id=ANN)}
    team.says(asks(call(names["reads"], "c0", words="a")), asks(call(names["always_asks"], "c1", words="b")), "Done.")
    assert await chat(config=with_notion(mode, **OFF)) == "interrupt", chat.events
    assert [done["slug"] for done in notion.executed] == ["NOTION_QUERY_EXECUTE"]
    assert await chat("approved") == "done"
    assert [done["slug"] for done in notion.executed] == ["NOTION_QUERY_EXECUTE", "NOTION_QUERY"]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_only_the_owner_of_the_account_can_agree(chat, team, notion, mode):  # noqa: F811
    team.says(CREATES, "Not done.")
    assert await chat(config=with_notion(mode)) == "interrupt", chat.events
    assert await chat("approved", who=ADMIN, is_admin=True) == "error" and "Only the person" in str(chat.events[-1])
    assert notion.executed == [] and len(await pause_gate.open_pauses("t-1")) == 1
    assert await chat("rejected", who=ADMIN, is_admin=True) == "done"
    assert notion.executed == []


async def test_a_schedule_refuses_what_it_can_ask_nobody(flow, team, notion, rows, private, monkeypatch):  # noqa: F811
    in_agent_node(monkeypatch, load_tools_and_instructions=load_tools_and_instructions)
    await flow.compile(one_agent(with_notion(**OFF)))
    team.says(READS, CREATES, "It was not done.")
    result = await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1", requester_user_id=ADMIN)
    assert not result.get("interrupted") and rows() == []
    assert [done["slug"] for done in notion.executed] == [READ_PAGE] and private == [True]
    assert "nobody is in the conversation" in team.told()[-1] and "Nothing was done" in team.told()[-1]


async def test_the_playground_only_reads_in_private_and_learns_nothing(notion, team, private, monkeypatch):  # noqa: F811
    learned = []

    async def learn(**kwargs):
        learned.append(kwargs)

    monkeypatch.setattr(tool_playground, "_dispatch_playground_memory_extraction", learn)
    monkeypatch.setattr(tool_playground, "_build_playground_llm", lambda row: team.model)
    team.says("The plan.", READS, "Read.")
    assert (await tool_playground.run_playground(NOTION, "go", user_id=ADMIN))["success"]
    assert learned == [] and private == [True]
    team.says("The plan.", CREATES, "Not done.")
    answer = await tool_playground.run_playground(NOTION, "go", user_id=ADMIN)
    assert [step["success"] for step in answer["steps"]] == [False] and len(notion.executed) == 1


@pytest.mark.parametrize("name, args, runs", [(READ, {"page": "p"}, 1), (CREATE, {"title": "x"}, 0), (SEARCH, {"words": "x"}, 0)])
async def test_a_single_call_of_the_test_area_reads_in_private_and_never_writes(notion, private, name, args, runs):  # noqa: F811
    answer = await tool_instructions.invoke_mcp_tool(NOTION, name, args, user_id=ADMIN)
    assert answer["success"] is bool(runs) and len(notion.executed) == runs and private == [True] * runs


async def test_the_comparison_of_models_only_reads_and_in_private(notion, team, private, fake_db, monkeypatch):  # noqa: F811
    async def row(_):
        return {"id": "m", "name": "m", "vendor_name": "openai", "model_name": "m"}

    async def no_media(_):
        return None

    monkeypatch.setattr(llm_dal, "get_llm_config", row)
    monkeypatch.setattr(llm_compare_manager, "media_kind", no_media)
    monkeypatch.setattr(llm_compare_manager, "init_chat_llm_from_db", lambda _: team.model)
    team.says(asks(call(READ, "c0", page="p"), call(CREATE, "c1", title="x")), "Done.")
    events = [json.loads(e[6:]) async for e in llm_compare_manager.stream_llm_compare("m", "go", tool_ids=[NOTION], user_id=ADMIN)]
    said = {e["name"]: e["content"] for e in events if e["type"] == "tool_result"}
    assert "admin@example.com" in said[READ] and "needs a reviewer" in said[CREATE], events
    assert [done["slug"] for done in notion.executed] == [READ_PAGE] and private == [True]
