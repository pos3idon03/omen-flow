"""A suite shows which tools an agent would use. Nothing really runs, and only builders change or start one."""

import json

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from app.features.simulator.suite_runner import run_suite_inline
from app.features.workflow import agent_tester, workflow_compiler, workflow_manager
from app.graph.nodes import code_exec_agent, document_ingestion_node
from app.graph.nodes.agent_node import factory
from tests.features.approvals.agent_kit import Team, agent_config, asks, call, one_agent

MAIL = call("send_mail", "c1", to="a@example.com")


@pytest.fixture
def team(monkeypatch):
    team, saver = Team(), MemorySaver()

    async def give():
        return saver

    monkeypatch.setattr(agent_tester, "get_async_postgres_saver", give)
    monkeypatch.setattr(workflow_compiler, "get_async_postgres_saver", give)
    team.install(monkeypatch)
    return team


@pytest.fixture
def simulate(fake_db, monkeypatch, team):
    """Run a suite of one message for an agent, or for a workflow with this agent."""
    async def run(kind, text="go", **config):
        config = agent_config(**{"skill_approval_configs": {}, **config})

        async def manifest(_):
            return one_agent(config)

        monkeypatch.setattr(workflow_manager, "get_manifest", manifest)
        fake_db.seed("standalone_agents", {"id": "a-1", "name": "Mailer", "config": config})
        fake_db.seed("simulator_test_suites", {
            "id": "s-1", "entity_type": kind, "entity_id": "a-1", "settings": {"run_static_analysis": False},
            "scenarios": [{"input_message": text}],
        })
        return (await run_suite_inline("s-1"))["results"][0]

    return run


@pytest.mark.parametrize("kind", ["agent", "workflow"])
@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_the_tools_are_mocks(team, simulate, kind, mode):
    team.says(asks(MAIL), "All sent.")
    result = await simulate(kind, mode=mode)
    assert team.ran == [] and not team.model.script
    if kind == "agent":
        assert result["actual_output"] == "All sent."
    assert json.loads(team.told()[0])["status"] == "success"


async def test_a_tool_gets_the_mock_of_its_kind(team, simulate):
    team.says(asks(call("searxng_search", "c1", text="x")), "Found.")
    await simulate("agent")
    assert team.ran == [] and "Mock search result" in team.told()[0]


async def test_tools_of_the_models_provider_are_mocks_too(team, simulate, monkeypatch):
    async def load(*args, **kwargs):
        metadata = [{"tool_id": "t", "name": "Code", "source_tool": "code_execution", "tool_names": ["code_execution"]}]
        return [{"code_execution": {}}], [], metadata, {"code_execution": "t"}, []

    monkeypatch.setattr(factory, "load_tools_and_instructions", load)
    team.says(asks(call("code_execution", "c1", query="1+1")), "2")
    bound = []
    monkeypatch.setattr(type(team.model), "bind_tools", lambda self, tools, **_: bound.append(tools) or self)
    await simulate("agent")
    assert bound and not [t for tools in bound for t in tools if isinstance(t, dict)]
    assert "Mock execution output" in team.told()[0]


async def test_code_is_not_run(team, simulate, monkeypatch):
    def started():
        raise AssertionError("a sandbox was started")

    monkeypatch.setattr(code_exec_agent, "CodeExecutor", started)
    team.says("```python\nprint(1)\n```", "One.")
    result = await simulate("agent", mode="code_exec")
    assert result["actual_output"] == "One."
    assert "Mock execution output" in team.model.seen[-1][-1].content


async def test_tools_for_attached_files_are_mocks_and_the_file_stays(team, simulate, monkeypatch):
    async def deleted(*args):
        raise AssertionError("the file of the suite was deleted")

    monkeypatch.setattr(factory, "cleanup_document_resources", deleted)
    monkeypatch.setattr(factory, "extract_document_ids", lambda messages: ["d-1"])
    team.says(asks(call("write_scratchpad", "c1", content="x")), "Read.")
    result = await simulate("agent")
    assert result["actual_output"] == "Read."
    assert json.loads(team.told()[0])["status"] == "success"


GUARDED = {"skill_approval_configs": {"mail": {"enabled": True, "notification_channel": "approvals_page"}}}


@pytest.mark.parametrize("kind", ["agent", "workflow"])
@pytest.mark.parametrize("mode,config", [
    ("solo", GUARDED), ("deep_agent", GUARDED),
    ("deep_agent", {"deep_agent_config": {"interrupt_tools": ["send_mail"]}}),
])
async def test_a_mock_needs_no_reviewer(team, simulate, fake_db, kind, mode, config):
    team.says(asks(MAIL), "All sent.")
    result = await simulate(kind, mode=mode, **config)
    assert team.ran == [] and fake_db.rows("approvals") == []
    assert json.loads(team.told()[0])["status"] == "success"
    if kind == "agent":
        assert result["actual_output"] == "All sent."


@pytest.mark.parametrize("kind", ["agent", "workflow"])
@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_the_result_says_which_tools_were_used(team, simulate, kind, mode):
    team.says(asks(MAIL), asks(call("searxng_search", "c2", text="x")), "All sent.")
    result = await simulate(kind, mode=mode)
    assert result["tool_sequence"] == ["send_mail", "searxng_search"]
    assert result["traces"][0]["tool_args"]["to"] == "a@example.com"
    assert "Mock search result" in result["traces"][1]["tool_response"]


async def test_one_scenario_does_not_have_the_tools_of_another(team, simulate):
    team.says(asks(MAIL), "All sent.", "Nothing to do.")
    assert len((await simulate("agent"))["traces"]) == 1
    assert (await simulate("agent"))["traces"] == []


async def test_files_are_not_stored(fake_db, monkeypatch):
    async def acted(*args, **kwargs):
        raise AssertionError("something was stored or read")

    for name in ("embed_and_store_chunks", "_get_attachment_bytes"):
        monkeypatch.setattr(document_ingestion_node, name, acted)
    node = await document_ingestion_node.create_document_ingestion_node(
        {"_simulator_dry_run": True, "embedding_model": "ollama/e"},
    )
    out = await node({"thread_id": "t-1", "messages": [HumanMessage(
        "[Attachment info: storage_path='pdf/a.pdf']\n[PDF content – b.pdf]:\nWe open at nine",
    )]})
    assert fake_db.rows("rag_stores") == fake_db.rows("rag_documents") == []
    assert "2 document(s)" in out["messages"][0].content
    assert out["agent_data"]["__doc_ingestion__"]["embedding_model"] == "ollama/e", "the agent has its tool for them"


ROUTES = [
    ("POST", "/simulator/suites", {"entity_type": "agent", "entity_id": "a-1"}),
    ("PUT", "/simulator/suites/s-1", {"name": "x"}),
    ("DELETE", "/simulator/suites/s-1", None),
    ("POST", "/simulator/suites/s-1/run", {}),
    ("POST", "/simulator/runs/r-1/baseline", None),
    ("POST", "/simulator/runs/r-1/export-phoenix", None),
]


@pytest.mark.parametrize("method,path,body", ROUTES)
async def test_only_builders_run_or_change_suites(client, fake_db, as_role, method, path, body):
    fake_db.seed("simulator_test_suites", {"id": "s-1", "entity_type": "agent", "entity_id": "a-1", "scenarios": []})
    as_role("Viewer")
    response = await client.request(method, path, json=body)
    assert (response.status_code, response.json()) == (403, {"detail": "Builder role or higher required"})
    assert len(fake_db.rows("simulator_test_suites")) == 1
    if method != "DELETE":  # fake_db cannot delete there
        as_role("Builder")
        assert (await client.request(method, path, json=body)).status_code != 403


async def test_everybody_still_reads_the_results(client, fake_db, as_role):
    as_role("Viewer")
    assert (await client.get("/simulator/suites")).status_code == 200
    assert (await client.get("/simulator/runs")).status_code == 200
