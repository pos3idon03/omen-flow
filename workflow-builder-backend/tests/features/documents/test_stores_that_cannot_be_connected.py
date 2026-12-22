"""The files of one conversation are no knowledge base for an agent: nobody can connect them, and no run reads them."""

import json
from contextlib import aclosing

import pytest
from langchain_core.messages import HumanMessage
from langgraph.graph import START, StateGraph

from app.dal import workflow_dal
from app.features.exchange.import_service import CURRENT_SCHEMA_VERSION
from app.features.rag import model_resolver, rag_query
from app.features.workflow import agent_tester
from app.graph.nodes import rag_node
from app.graph.state import WorkflowState
from tests.features.approvals.agent_kit import agent_config, asks, call
from tests.features.approvals.conftest import agents, team  # noqa: F401

SHARED, ANNS, LOOSE = (f"00000000-0000-0000-0000-0000000000{n}" for n in ("c1", "c2", "c3"))
WORKFLOW, NODE, AGENT = (f"00000000-0000-0000-0000-0000000000{n}" for n in ("a1", "a2", "a3"))
REFUSED = "holds the files of one conversation"


@pytest.fixture(autouse=True)
def stores(fake_db, fake_redis, monkeypatch):
    async def no_names(**kwargs):
        return []

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    for store_id, config in ((SHARED, {}), (ANNS, {"thread_id": "t-1"}), (LOOSE, {"thread_id": ""})):
        fake_db.seed("rag_stores", {
            "id": store_id, "name": f"store {store_id[-2:]}", "mode": "vector", "status": "ready", "config": config,
        })
    fake_db.seed("workflows", {"id": WORKFLOW, "name": "W", "created_at": "2026-01-01T00:00:00+00:00"})
    fake_db.seed("nodes", {"id": NODE, "workflow_id": WORKFLOW, "node_type": "rag", "name": "Files", "config": {}})
    fake_db.seed("standalone_agents", {"id": AGENT, "name": "A", "config": {}, "created_at": "2026-01-01T00:00:00+00:00"})
    fake_db.seed("conversation_owners", {"thread_id": "t-1", "user_id": "ann"})


def node(config: dict) -> dict:
    return {"id": "x", "node_type": "agent", "name": "Files", "config": config}


async def save(client, way: str, config: dict):
    if way == "import a workflow" or way == "import an agent":
        bundle = {"schema_version": CURRENT_SCHEMA_VERSION, "workflows": [], "agents": []}
        if way == "import an agent":
            bundle["agents"] = [{"id": "x", "name": "B", "config": config}]
        else:
            bundle["workflows"] = [{"id": "x", "name": "B", "nodes": [node(config)], "edges": []}]
        return await client.post(
            "/exchange/import", files={"file": ("b.json", json.dumps(bundle).encode(), "application/json")},
        )
    method, url, more = {
        "create a node": ("POST", f"/workflows/{WORKFLOW}/nodes", {"node_type": "agent", "name": "B"}),
        "change a node": ("PUT", f"/workflows/{WORKFLOW}/nodes/{NODE}", {}),
        "create an agent": ("POST", "/agents", {"name": "B"}),
        "change an agent": ("PUT", f"/agents/{AGENT}", {}),
    }[way]
    return await client.request(method, url, json={**more, "config": config})


WAYS = ["create a node", "change a node", "create an agent", "change an agent", "import a workflow", "import an agent"]


@pytest.mark.parametrize("role,who", [("Builder", "ann"), ("SuperAdmin", "eve")])
@pytest.mark.parametrize("way", WAYS)
async def test_nobody_connects_the_files_of_a_conversation(client, as_role, fake_db, way, role, who):
    """Not the owner of the conversation either: others use the agent too."""
    as_role(role, who)
    before = {name: [dict(row) for row in fake_db.rows(name)] for name in ("workflows", "nodes", "standalone_agents")}
    for store in (ANNS, ANNS.upper(), f"{{{ANNS}}}", ANNS.replace("-", ""), LOOSE):
        for config in ({"rag_store_id": store}, {"rag_config": {"rag_store_id": store}}):
            response = await save(client, way, config)
            assert response.status_code == 422 and REFUSED in response.text
    assert {name: fake_db.rows(name) for name in before} == before


@pytest.mark.parametrize("way", WAYS)
async def test_a_knowledge_base_for_everybody_is_connected(client, way):
    for config in ({"rag_store_id": SHARED}, {"rag_config": {"rag_store_id": SHARED}}, {"rag_store_id": ""}, {"rag_config": None}):
        response = await save(client, way, config)
        assert response.status_code in (200, 201), response.text


# -- what was connected before, or past the routes -------------------------------------------------------------

@pytest.fixture
def searched(monkeypatch) -> list[str]:
    asked: list[str] = []

    async def search(store_id, *args, **kwargs):
        asked.append(store_id)
        return {"context_text": f"text of {store_id}"}

    async def model(name):
        return "m"

    monkeypatch.setattr(rag_query, "hybrid_search", search)
    monkeypatch.setattr(rag_node, "hybrid_search", search)
    for name in ("resolve_rag_embedding_model", "resolve_rag_llm_model"):
        monkeypatch.setattr(model_resolver, name, model)
        monkeypatch.setattr(rag_node, name, model)
    return asked


READ = [(SHARED, "t-1", True), (SHARED, "t-2", True), (ANNS, "t-1", True), (ANNS, "t-2", False), (LOOSE, "t-1", False), (LOOSE, "", False)]


@pytest.mark.parametrize("store,thread,read", READ)
async def test_a_node_reads_only_the_files_of_the_conversation_that_runs(searched, store, thread, read):
    step = await rag_node.create_rag_node({"rag_store_id": store, "node_name": "Files"})
    graph = StateGraph(WorkflowState).add_node("files", step).add_edge(START, "files").compile()
    said = await graph.ainvoke({"messages": [HumanMessage("What is in it?")]}, {"configurable": {"thread_id": thread}})
    assert searched == ([store] if read else [])
    assert (store in str(said["messages"])) == read
    assert read or f"store {store[-2:]}" not in str(said["messages"]), "nor is its name told"


@pytest.mark.parametrize("store,thread,read", [case for case in READ if case[1]])
async def test_so_does_an_agent(agents, team, fake_db, searched, store, thread, read):  # noqa: F811
    """It is given what was found, and has a tool to search again."""
    fake_db.seed("standalone_agents", {
        "id": "a-9", "name": "Reader", "config": agent_config(rag_config={"rag_store_id": store}),
    })
    team.says(asks(call("query_knowledge_store", "c1", query="more")), "Done.")
    async with aclosing(agent_tester.run_standalone_agent_stream(
        "a-9", "What is in it?", thread_id=thread, requester_user_id="ann",
    )) as said:
        events = [event async for event in said]
    assert events[-1]["type"] == "done"
    assert searched == ([store, store] if read else [])
    given = str(team.model.seen)
    assert (f"text of {store}" in given) == read and (f"store {store[-2:]}" in given) == read
