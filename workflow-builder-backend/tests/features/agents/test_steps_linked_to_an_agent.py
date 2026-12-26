"""A step that is linked to an agent has the config of the agent, of now or of one version, and only instructions of its own."""

import json

import pytest

from app.dal import node_dal, workflow_dal
from app.features.versioning.git_repo import version_repo
from app.features.workflow import workflow_executor, workflow_manager
from app.models.agent_link import of_the_agent, to_store, unlinked, with_agent

WF, AGENT = "00000000-0000-0000-0000-0000000000f1", "00000000-0000-0000-0000-0000000000f2"
CONFIG = {"prompt": {"role": "Clerk", "task": "Answer."}, "skills": ["t-1"], "execution_mode": "solo"}


@pytest.fixture
def db(fake_db):
    fake_db.seed("workflows", {"id": WF, "name": "Support", "created_at": "2026-01-01"})
    fake_db.seed("standalone_agents", {"id": AGENT, "name": "Mailer", "description": "", "config": CONFIG})
    return fake_db


@pytest.fixture
def add(client, db):
    async def add(version=None, status=201, **config):
        config = {"agent_link": {"agent_id": AGENT, "version": version}, **config}
        answer = await client.post(f"/workflows/{WF}/nodes", json={"node_type": "agent", "name": "Reply", "config": config})
        assert answer.status_code == status, answer.text
        return answer.json()["node"] if status == 201 else answer.json()["detail"]
    return add


@pytest.fixture
def change(client):
    async def change(**prompt):
        config = {**CONFIG, "prompt": {**CONFIG["prompt"], **prompt}}
        assert (await client.put(f"/agents/{AGENT}", json={"config": config})).status_code == 200
    return change


async def step():
    """As a run gets it."""
    [node] = (await workflow_manager.get_manifest(WF))["nodes"]
    return node["config"]


async def test_a_step_always_has_the_newest_agent(add, change, db):
    await add(position={"x": 1, "y": 2}, prompt={"role": "Sent by a client"})
    assert db.rows("nodes")[0]["config"] == {"agent_link": {"agent_id": AGENT, "version": None}, "position": {"x": 1, "y": 2}}
    assert of_the_agent(await step()) == CONFIG
    before = await workflow_executor.workflow_fingerprint(WF)
    await change(role="Writer")
    assert (await step())["prompt"]["role"] == "Writer"
    assert await workflow_executor.workflow_fingerprint(WF) != before, "a schedule that uses an account asks again"


async def test_a_step_on_a_version_changes_only_when_somebody_says_so(add, change, client, db, monkeypatch):
    node = await add("current")
    sha = node["config"]["agent_link"]["version"]
    assert len(sha) == 40
    await change(role="Writer")
    assert (await step())["prompt"]["role"] == "Clerk"

    async def gone(*args):
        raise OSError

    url = f"/workflows/{WF}/nodes/{node['id']}"
    with monkeypatch.context() as m:
        m.setattr(version_repo, "show", gone)
        sent = {**node["config"], "prompt": {"role": "Sent by a client"}, "step_instructions": "Be short."}
        assert (await client.put(url, json={"config": sent})).status_code == 200, "its version is in the step"
    assert (await step())["prompt"]["role"] == "Clerk"

    assert (await client.put(url, json={"config": {"agent_link": {"agent_id": AGENT}}})).status_code == 200
    assert (await step())["prompt"] == {"role": "Writer", "task": "Answer."}
    assert (await client.put(url, json={"config": {"agent_link": {"agent_id": AGENT, "version": sha}}})).status_code == 200
    assert (await step())["prompt"]["role"] == "Clerk"


@pytest.mark.parametrize("version", [None, "current"])
async def test_its_own_instructions_come_after_the_task_and_are_replaced_whole(add, client, version):
    node = await add(version, step_instructions="Be short.")
    assert node["config"]["prompt"]["task"] == "Answer.\n\n## Only for this step\nBe short."
    url = f"/workflows/{WF}/nodes/{node['id']}"
    await client.patch(f"{url}/position", json={"x": 5, "y": 6})
    for text, task in (("Be kind.", "Answer.\n\n## Only for this step\nBe kind."), ("", "Answer.")):
        config = await step()
        assert (await client.put(url, json={"config": {**config, "step_instructions": text}})).status_code == 200
        config = await step()
        assert config["prompt"]["task"] == task and config["position"] == {"x": 5, "y": 6}


async def test_unlinked_it_is_a_copy_that_does_the_same(add, change, client):
    node = await add(step_instructions="Be short.")
    own = unlinked(node["config"])
    assert (await client.put(f"/workflows/{WF}/nodes/{node['id']}", json={"config": own})).status_code == 200
    await change(role="Writer")
    config = await step()
    assert "agent_link" not in config and config["prompt"] == {"role": "Clerk", "task": "Answer.\n\n## Only for this step\nBe short."}


async def test_an_agent_that_steps_follow_is_not_deleted(add, client, db):
    node = await add()
    answer = await client.delete(f"/agents/{AGENT}")
    assert answer.status_code == 409 and "'Support: Reply'" in answer.json()["detail"] and db.rows("standalone_agents")
    await client.put(f"/workflows/{WF}/nodes/{node['id']}", json={"config": {"agent_link": {"agent_id": AGENT, "version": "current"}}})
    assert (await client.delete(f"/agents/{AGENT}")).status_code == 204
    assert of_the_agent(await step()) == CONFIG, "it has its version itself"


async def test_a_step_whose_agent_is_gone_does_not_run_without_instructions(add, client, db):
    node = await add()
    db.table("standalone_agents").delete().eq("id", AGENT).execute()
    answer = await client.post(f"/workflows/{WF}/compile")
    assert answer.status_code == 422 and "does not exist any more" in answer.json()["detail"]
    assert (await client.get(f"/workflows/{WF}")).json()["nodes"][0]["config"]["agent_link"]["missing"], "the editor can open it"
    assert "does not exist" in await add(status=422)
    assert (await client.put(f"/workflows/{WF}/nodes/{node['id']}", json={"config": {"prompt": {"role": "Own"}}})).status_code == 200


@pytest.mark.parametrize("sent", [
    {"agent_link": "x"}, {"agent_link": {}}, {"agent_link": {"agent_id": AGENT, "version": "--output=x"}},
    {"agent_link": {"agent_id": AGENT}, "step_instructions": ["x"]}, {"agent_link": {"agent_id": AGENT}, "step_instructions": "x" * 20_001},
])
async def test_what_is_no_link_is_refused(client, db, sent):
    answer = await client.post(f"/workflows/{WF}/nodes", json={"node_type": "agent", "name": "Reply", "config": sent})
    assert answer.status_code == 422 and not db.rows("nodes")


async def test_who_uses_an_agent(add, change, client):
    await add()
    await add("current")

    async def states():
        return sorted(s["state"] for s in (await client.get(f"/agents/{AGENT}/uses")).json()["steps"])

    assert await states() == ["current", "follows"]
    await change(role="Writer")
    assert await states() == ["behind", "follows"]


async def test_two_steps_of_one_agent_share_nothing_that_a_run_could_change(add):
    await add()
    await add()
    one, other = (await workflow_manager.get_manifest(WF))["nodes"]
    one["config"]["prompt"]["role"] = "Changed"
    one["config"]["skills"].append("t-2")
    assert of_the_agent(other["config"]) == CONFIG and of_the_agent((await node_dal.get_node(one["id"]))["config"]) == CONFIG


async def test_an_export_has_the_whole_step_and_no_link(add, client, db, monkeypatch):
    async def no_names(**kwargs):
        return []

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    await add(step_instructions="Be short.")
    bundle = (await client.post("/exchange/export", json={"workflow_ids": [WF], "agent_ids": []})).json()
    config = bundle["workflows"][0]["nodes"][0]["config"]
    assert "agent_link" not in config and config["prompt"]["task"].endswith("Be short.")
    bundle["workflows"][0]["nodes"][0]["config"] = {**config, "agent_link": {"agent_id": "from-elsewhere"}}
    answer = await client.post("/exchange/import", files={"file": ("w.json", json.dumps(bundle), "application/json")})
    assert answer.status_code == 200, answer.text
    assert "agent_link" not in db.rows("nodes")[1]["config"] and db.rows("nodes")[1]["config"]["prompt"]["role"] == "Clerk"


@pytest.mark.parametrize("version", [None, "a" * 40])
def test_what_is_stored_and_read_again_is_the_same(version):
    config = {"agent_link": {"agent_id": AGENT, "version": version}, "step_instructions": "Be short.", "position": {"x": 1, "y": 1}}
    whole = with_agent(config, CONFIG)
    stored = to_store(whole)
    assert with_agent(stored, stored if version else CONFIG) == whole and of_the_agent(whole) == CONFIG
