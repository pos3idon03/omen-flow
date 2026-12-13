"""An agent names its model and may name an address. The saved key is used only where its configuration sends it."""

import json
import uuid

import pytest

from app.dal import llm_dal
from app.features.workflow import node_tester
from app.features.workflow.llm_provider import resolve_llm_config
from app.utils.errors import WorkflowBuilderError

HOME, AWAY = "https://models.example/v1", "https://elsewhere.example/v1"
MODEL = {"vendor_name": "openai", "name": "gpt"}


@pytest.fixture
def config(fake_db):
    """Store a config of the model ``gpt``. Returns its id."""

    async def seed(base_url=HOME, api_key="sk-saved", vendor="openai") -> str:
        row = await llm_dal.create_llm_config({
            "id": str(uuid.uuid4()), "vendor_name": vendor, "name": "gpt", "type": "read_only",
            "status": "production", "api_key": api_key, "base_url": base_url, "max_tokens": 10, "temperature": 0.0,
        })
        return row["id"]

    return seed


FOREIGN = {
    "another address": {"llm": MODEL, "base_url": AWAY},
    "another address beside the name": {"llm": {**MODEL, "base_url": AWAY}},
    "flat": {**MODEL, "base_url": AWAY},
    "another vendor": {"llm": {**MODEL, "vendor_name": "mistral"}, "base_url": HOME},
}


def named(inline: dict, config_id: str | None) -> dict:
    return {**inline, **({"config_id": config_id} if config_id else {})}


@pytest.mark.parametrize("kind", FOREIGN)
async def test_the_key_is_not_used_elsewhere(config, kind):
    config_id = await config()
    with pytest.raises(WorkflowBuilderError) as refused:
        await resolve_llm_config(named(FOREIGN[kind], config_id))
    assert "key" in refused.value.message and "sk-" not in refused.value.message and refused.value.status_code == 422


@pytest.mark.parametrize("saved,kind", [
    (HOME, "another address"), (None, "another address"), (None, "another address beside the name"), (HOME, "flat"),
])
async def test_the_key_of_a_model_found_by_its_name_is_not_used_elsewhere(config, saved, kind):
    await config(saved)
    with pytest.raises(WorkflowBuilderError):
        await resolve_llm_config(FOREIGN[kind])


@pytest.mark.parametrize("address", [{}, {"base_url": HOME}, {"base_url": f" {HOME}/ "}])
@pytest.mark.parametrize("by_id", [True, False])
async def test_the_key_is_used_at_its_own_address(config, address, by_id):
    config_id = await config()
    resolved = await resolve_llm_config(named({"llm": MODEL, **address}, config_id if by_id else None))
    assert resolved["api_key"] == "sk-saved" and resolved["base_url"].strip(" /") == HOME


async def test_a_model_is_saved_twice_for_two_addresses(config):
    await config(AWAY, "sk-away")
    await config(HOME, "sk-home")
    assert (await resolve_llm_config({"llm": MODEL, "base_url": HOME}))["api_key"] == "sk-home"


async def test_an_address_without_a_saved_key_stays(config):
    """Like a model on the user's own machine."""
    config_id = await config(api_key="")
    assert "api_key" not in await resolve_llm_config(named({"llm": MODEL, "base_url": AWAY}, config_id))


async def test_a_key_of_its_own_goes_where_the_agent_says(config):
    inline = {"llm": MODEL, "base_url": AWAY, "api_key": "sk-mine", "config_id": await config()}
    assert await resolve_llm_config(inline) == inline


# -- saving ---------------------------------------------------------------------------

ID = str(uuid.uuid4())


@pytest.fixture
def saved(fake_db):
    fake_db.seed("standalone_agents", {"id": ID, "name": "Mailer", "config": {}})
    fake_db.seed("workflows", {"id": ID, "name": "Mail"})
    fake_db.seed("nodes", {"id": ID, "workflow_id": ID, "name": "Mailer", "node_type": "agent", "config": {}})
    return lambda: [r["config"] for table in ("standalone_agents", "nodes") for r in fake_db.rows(table)]


SAVES = [
    ("POST", "/agents", {"name": "x"}), ("PUT", f"/agents/{ID}", {}),
    ("POST", f"/workflows/{ID}/nodes", {"name": "x", "node_type": "agent"}), ("PUT", f"/workflows/{ID}/nodes/{ID}", {}),
]


@pytest.mark.parametrize("method,path,body", SAVES)
async def test_an_agent_with_another_address_is_not_saved(client, config, saved, method, path, body):
    llm_config = named(FOREIGN["another address"], await config())
    r = await client.request(method, path, json={**body, "config": {"llm_config": llm_config}})
    assert r.status_code == 422 and "key" in r.json()["detail"] and "sk-" not in r.text
    assert saved() == [{}, {}]


@pytest.mark.parametrize("method,path,body", SAVES)
async def test_an_agent_with_the_address_of_its_model_is_saved_without_the_key(
    client, config, saved, method, path, body,
):
    llm_config = named({"llm": MODEL, "base_url": HOME}, await config())
    r = await client.request(method, path, json={**body, "config": {"llm_config": llm_config}})
    assert r.status_code in (200, 201), r.text
    assert {"llm_config": llm_config} in saved() and "sk-" not in json.dumps(saved())


async def test_an_imported_agent_comes_with_a_warning(client, config):
    """The whole bundle is not refused for it: the agent cannot run until its model is chosen again."""
    await config()
    agent = {"id": "a", "name": "Mailer", "config": {"llm_config": FOREIGN["another address"]}}
    bundle = json.dumps({"schema_version": "1.0", "agents": [agent], "workflows": []})
    r = await client.post("/exchange/import", files={"file": ("bundle.json", bundle, "application/json")})
    assert r.status_code in (200, 201), r.text
    [warning] = r.json()["warnings"]
    assert warning["field"] == "llm_config.base_url" and "key" in warning["message"]


async def test_an_agent_that_was_saved_before_says_why_it_does_not_run(config, fake_db):
    llm_config = named(FOREIGN["another address"], await config())
    fake_db.seed("nodes", {
        "id": "n", "workflow_id": ID, "name": "Mailer", "node_type": "agent", "config": {"llm_config": llm_config},
    })
    with pytest.raises(WorkflowBuilderError, match="key"):
        _ = [e async for e in node_tester.run_agent_node_test_stream("n", "go")]
