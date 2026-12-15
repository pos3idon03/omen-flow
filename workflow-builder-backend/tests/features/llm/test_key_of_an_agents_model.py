"""An agent names its model and may name an address. The saved key is used only where its configuration sends it.

An agent that names a saved configuration gets the model, the address and the key from there.
"""

import json
import uuid

import pytest

from app.dal import llm_dal
from app.features.workflow import deep_agent_runner, llm_provider, node_tester, workflow_executor
from app.features.workflow.llm_provider import resolve_llm_config
from app.graph.nodes.agent_node import factory as agent_factory
from app.graph.nodes.supervisor_node import factory as supervisor_factory
from app.utils.errors import WorkflowBuilderError
from app.utils.llm_compat import detect_vendor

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


def used(resolved: dict) -> tuple:
    """What a model is asked with."""
    return (
        llm_provider._extract_model_string(resolved), llm_provider._extract_base_url(resolved), resolved.get("api_key"),
    )


@pytest.mark.parametrize("kind", FOREIGN)
async def test_a_saved_configuration_wins_over_what_was_copied(config, kind):
    """The address, the vendor or the model was changed after it was chosen for the agent."""
    inline = named({**FOREIGN[kind], "temperature": 0.7, "api_key": "sk-old", "type": "ocr"}, await config())
    resolved = await resolve_llm_config(inline)
    assert used(resolved) == ("openai/gpt", HOME, "sk-saved")
    assert (resolved["temperature"], resolved["type"]) == (0.7, "read_only"), "only the agent's own settings stay"
    assert AWAY not in str(resolved) and used(await resolve_llm_config(resolved)) == used(resolved)


async def test_a_copied_address_is_not_used_when_the_configuration_has_none(config):
    inline = named({"llm": {**MODEL, "name": "old"}, "base_url": AWAY}, await config(None))
    assert used(await resolve_llm_config(inline)) == ("openai/gpt", None, "sk-saved")


@pytest.mark.parametrize("gone", ["00000000-0000-0000-0000-0000000000a2", "of-another-installation"])
async def test_without_its_configuration_the_old_rule_holds(config, gone):
    await config()
    with pytest.raises(WorkflowBuilderError) as refused:
        await resolve_llm_config(named(FOREIGN["another address"], gone))
    assert "key" in refused.value.message and "sk-" not in refused.value.message and refused.value.status_code == 422
    assert used(await resolve_llm_config(named({"llm": MODEL}, gone))) == ("openai/gpt", HOME, "sk-saved")


async def test_the_copied_address_is_not_asked_while_the_database_is_away(config, monkeypatch):
    async def away(_):
        raise ConnectionError("no database")

    inline = named({"llm": MODEL, "base_url": AWAY}, await config())
    monkeypatch.setattr(llm_dal, "get_llm_config", away)
    with pytest.raises(ConnectionError):
        await resolve_llm_config(inline)


OWN = {"api_key": "sk-own"}


@pytest.mark.parametrize("saved_key", ["sk-saved", None])
@pytest.mark.parametrize(("own", "address"), [
    ({"llm": {**MODEL, **OWN}}, None), ({"llm": MODEL, **OWN}, None), ({**MODEL, **OWN}, None),
    ({"llm": {**MODEL, **OWN, "base_url": AWAY}}, AWAY), ({"llm": {**MODEL, **OWN}, "base_url": AWAY}, AWAY),
    ({"llm": {**MODEL, "base_url": AWAY}, **OWN}, AWAY),
])
async def test_the_key_of_the_agent_goes_only_to_the_address_of_the_agent(config, own, address, saved_key):
    """A saved configuration of the same model can be at another address."""
    await config(api_key=saved_key)
    assert used(await llm_provider.model_in_use(own)) == ("openai/gpt", address, "sk-own")


async def test_an_address_beside_the_name_is_not_replaced_by_that_of_a_configuration_without_a_key(config):
    await config(api_key=None)
    assert used(await llm_provider.model_in_use({"llm": {**MODEL, "base_url": AWAY}})) == ("openai/gpt", AWAY, None)


@pytest.mark.parametrize("create", [agent_factory.create_agent_node, supervisor_factory.create_supervisor_node])
async def test_a_node_is_built_for_the_model_of_the_configuration(config, monkeypatch, create):
    """The vendor decides how messages are written, and the deep mode builds a model of its own from these settings."""
    class Seen(Exception):
        pass

    def stop(llm_config):
        raise Seen(used(llm_config))

    monkeypatch.setitem(create.__globals__, "detect_vendor", stop)
    with pytest.raises(Seen) as seen:
        await create({"llm_config": named(FOREIGN["another vendor"], await config())})
    assert seen.value.args == (("openai/gpt", HOME, "sk-saved"),)


@pytest.mark.parametrize("create", [agent_factory.create_agent_node, supervisor_factory.create_supervisor_node])
async def test_a_node_without_a_model_is_built_for_the_one_of_the_settings(fake_db, monkeypatch, create):
    """It was taken for Gemini, whose settings no other provider accepts."""
    class Seen(Exception):
        pass

    def stop(llm_config):
        raise Seen(detect_vendor(llm_config))

    monkeypatch.setenv("LLM_MODEL", "openrouter/some-model")
    monkeypatch.setitem(create.__globals__, "adapter_for", stop)
    with pytest.raises(Seen, match="openrouter"):
        await create({})


async def test_the_deep_mode_asks_the_same_address(config, monkeypatch):
    asked = {}
    monkeypatch.setattr("langchain.chat_models.init_chat_model", lambda model, **kwargs: asked.update(kwargs, model=model))
    llm_config = await resolve_llm_config({"config_id": await config()})
    deep_agent_runner._ensure_compatible_model(object(), llm_config)
    assert (asked["model"], asked["base_url"], asked["api_key"]) == ("openai:gpt", HOME, "sk-saved")


async def test_a_running_workflow_notices_a_changed_model(config, monkeypatch):
    built = []

    async def manifest(_):
        return {"nodes": []}

    async def build(workflow_id, manifest):
        built.append(workflow_id)
        return object(), manifest

    monkeypatch.setattr("app.features.workflow.workflow_manager.get_manifest", manifest)
    monkeypatch.setattr(workflow_executor, "compile_workflow", build)
    monkeypatch.setattr(workflow_executor, "_compiled_cache", {})
    config_id = await config()
    for _ in range(2):
        await workflow_executor._get_or_compile("wf-1")
    assert len(built) == 1
    await llm_dal.update_llm_config(config_id, {"base_url": AWAY})
    await workflow_executor._get_or_compile("wf-1")
    assert len(built) == 2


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
    await config(api_key="")
    assert used(await resolve_llm_config({"llm": MODEL, "base_url": AWAY})) == ("openai/gpt", AWAY, None)


async def test_a_key_of_its_own_goes_where_the_agent_says(config):
    await config()
    inline = {"llm": MODEL, "base_url": AWAY, "api_key": "sk-mine"}
    assert await resolve_llm_config(inline) == inline


# -- saving ---------------------------------------------------------------------------

ID = "00000000-0000-0000-0000-0000000000a3"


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
    await config()
    r = await client.request(method, path, json={**body, "config": {"llm_config": FOREIGN["another address"]}})
    assert r.status_code == 422 and "key" in r.json()["detail"] and "sk-" not in r.text
    assert saved() == [{}, {}]


@pytest.mark.parametrize("copied", [HOME, AWAY])
@pytest.mark.parametrize("method,path,body", SAVES)
async def test_an_agent_that_names_its_configuration_is_saved_without_the_key(
    client, config, saved, method, path, body, copied,
):
    llm_config = named({"llm": MODEL, "base_url": copied}, await config())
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
    await config()
    llm_config = FOREIGN["another address"]
    fake_db.seed("nodes", {
        "id": "n", "workflow_id": ID, "name": "Mailer", "node_type": "agent", "config": {"llm_config": llm_config},
    })
    with pytest.raises(WorkflowBuilderError, match="key"):
        _ = [e async for e in node_tester.run_agent_node_test_stream("n", "go")]
