"""A prompt is an object with a role, a task and so on. A text in its place is refused, not a crash when the workflow is built."""

import json

import pytest

from app.features.workflow import agent_tester
from app.features.workflow.workflow_compiler import compile_workflow
from app.utils.errors import WorkflowBuilderError

WF, NODE, AGENT = (f"00000000-0000-0000-0000-0000000000{n}" for n in ("f1", "e1", "a1"))
BAD = [{"prompt": "You write mails."}, {"prompt": ["You write mails."]}]
FINE = [{"prompt": {"role": "You write mails."}}, {"prompt": {}}, {"prompt": None}, {}]


@pytest.fixture
def saved(fake_db):
    fake_db.seed("workflows", {"id": WF, "name": "Mailer"})
    fake_db.seed("nodes", {"id": NODE, "workflow_id": WF, "node_type": "agent", "name": "Writer", "config": {}})
    fake_db.seed("standalone_agents", {"id": AGENT, "name": "Writer", "config": {}})
    return fake_db


@pytest.fixture(autouse=True)
def no_names_taken(monkeypatch):
    async def none():  # the real query joins two tables, which the fake database cannot
        return set()

    monkeypatch.setattr("app.features.exchange.import_service._fetch_existing_workflow_names", none)


def bundle(config: dict) -> dict:
    node = {"id": "n", "node_type": "agent", "name": "Writer", "config": config}
    return {"schema_version": "1.0", "workflows": [{"id": "w", "name": "New", "nodes": [node]}], "agents": []}


SAVE = {
    "new node": ("POST", f"/workflows/{WF}/nodes", lambda c: {"node_type": "agent", "name": "Writer", "config": c}),
    "node": ("PUT", f"/workflows/{WF}/nodes/{NODE}", lambda c: {"config": c}),
    "new agent": ("POST", "/agents", lambda c: {"name": "Writer", "config": c}),
    "agent": ("PUT", f"/agents/{AGENT}", lambda c: {"config": c}),
    "import": ("POST", "/exchange/import", bundle),
}


def sent(way: str, body: dict) -> dict:
    return {"files": {"file": ("b.json", json.dumps(body))}} if way == "import" else {"json": body}


@pytest.mark.parametrize("config", BAD)
@pytest.mark.parametrize("way", SAVE)
async def test_it_is_not_saved(client, saved, way, config):
    method, path, body = SAVE[way]
    before = repr([saved.rows(t) for t in ("workflows", "nodes", "standalone_agents")])
    response = await client.request(method, path, **sent(way, body(config)))
    assert response.status_code == 422 and "prompt" in response.json()["detail"], response.text
    assert repr([saved.rows(t) for t in ("workflows", "nodes", "standalone_agents")]) == before


@pytest.mark.parametrize("config", FINE)
@pytest.mark.parametrize("way", SAVE)
async def test_every_other_one_is(client, saved, way, config):
    method, path, body = SAVE[way]
    assert (await client.request(method, path, **sent(way, body(config)))).status_code in (200, 201)


def two_agents(config: dict) -> dict:
    nodes = [
        {"id": "s", "node_type": "start", "name": "s"},
        {"id": NODE, "node_type": "agent", "name": "Writer", "config": dict(config)},  # the compiler writes into it
        {"id": AGENT, "node_type": "agent", "name": "Sender", "config": {}},
    ]
    edges = [{"id": f"{a}{b}", "source_id": a, "target_id": b} for a, b in (("s", NODE), (NODE, AGENT))]
    return {"name": "Mailer", "nodes": nodes, "edges": edges}


@pytest.mark.parametrize("config", BAD)
async def test_one_that_was_saved_before_is_named_when_the_workflow_is_built(client, fake_db, monkeypatch, config):
    async def manifest(_):
        return two_agents(config)

    monkeypatch.setattr("app.features.workflow.workflow_compiler.get_manifest", manifest)
    response = await client.post(f"/workflows/{WF}/compile")
    assert response.status_code == 400 and "'Writer'" in response.json()["detail"] and "prompt" in response.json()["detail"]


@pytest.mark.parametrize("config", FINE)
async def test_the_others_are_built(fake_db, config):
    assert (await compile_workflow(WF, manifest=two_agents(config)))[0]


async def test_and_when_an_agent_is_started(saved, fake_redis):
    saved.rows("standalone_agents")[0]["config"] = BAD[0]
    with pytest.raises(WorkflowBuilderError) as refused:
        [e async for e in agent_tester.run_standalone_agent_stream(AGENT, "hi")]
    assert refused.value.status_code == 400 and "prompt" in refused.value.message
