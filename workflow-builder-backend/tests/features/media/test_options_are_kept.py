"""The image options of an agent and of a step of a workflow survive saving, export and import. Unknown ones are refused."""

import pytest

from app.features.exchange import export_service, import_service
from app.models.llm import LLMConfig

OPTIONS = {"resolution": "2K", "aspect_ratio": "16:9", "quality": "low", "output_format": "png", "duration": 5, "generate_audio": False}
LLM = {"llm": {"vendor_name": "openrouter", "name": "maker/m", "type": "image_generation"}, "media_options": OPTIONS}
BAD = [{"size": "1K"}, {"duration": "long"}, {"resolution": 5}, {"resolution": "x" * 50}, {"generate_audio": "yes"}, "4K", ["4K"]]


async def test_an_agent_keeps_them(client, fake_db):
    made = await client.post("/agents", json={"name": "Painter", "config": {"llm_config": LLM}})
    assert made.status_code == 201, made.text
    path = f"/agents/{made.json()['id']}"
    assert (await client.get(path)).json()["config"]["llm_config"]["media_options"] == OPTIONS
    changed = {"llm_config": {**LLM, "media_options": {"quality": "high"}}}
    assert (await client.put(path, json={"config": changed})).status_code == 200
    assert (await client.get(path)).json()["config"]["llm_config"]["media_options"] == {"quality": "high"}


@pytest.mark.parametrize("bad", BAD)
async def test_an_agent_with_unknown_ones_is_not_saved(client, fake_db, bad):
    r = await client.post("/agents", json={"name": "Painter", "config": {"llm_config": {**LLM, "media_options": bad}}})
    assert r.status_code == 422 and "image options" in r.json()["detail"]
    assert fake_db.rows("standalone_agents") == []


def bundle(options) -> dict:
    llm = {**LLM, "media_options": options}
    return {
        "schema_version": import_service.CURRENT_SCHEMA_VERSION,
        "workflows": [{"id": "w", "name": "W", "edges": [], "nodes": [
            {"id": "a", "node_type": "agent", "name": "Painter", "config": {"llm_config": llm}},
        ]}],
        "agents": [{"id": "x", "name": "Alone", "config": {"llm_config": llm}}],
    }


async def test_they_are_exported_and_imported(fake_db):
    result = await import_service.import_bundle(bundle(OPTIONS))
    exported, _ = await export_service.export_bundle(
        [str(ref.new_id) for ref in result.workflows], [str(ref.new_id) for ref in result.agents],
    )
    configs = [exported.workflows[0].nodes[0], exported.agents[0]]
    configs = [(item if isinstance(item, dict) else item.model_dump())["config"] for item in configs]
    assert [config["llm_config"]["media_options"] for config in configs] == [OPTIONS, OPTIONS]
    assert fake_db.rows("standalone_agents")[0]["config"]["llm_config"]["media_options"] == OPTIONS


async def test_a_bundle_with_unknown_ones_is_not_imported(fake_db):
    with pytest.raises(import_service.WorkflowBuilderError, match="image options"):
        await import_service.import_bundle(bundle({"size": "1K"}))
    assert fake_db.rows("workflows") == []


def test_the_model_of_a_config_has_them():
    assert LLMConfig.model_validate(LLM).media_options.model_dump() == OPTIONS
