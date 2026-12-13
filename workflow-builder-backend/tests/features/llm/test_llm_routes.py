"""Who may change model configs and compare models, and where a saved key may be sent."""

import uuid

import pytest

from app.dal import llm_dal
from app.routes import llm as llm_routes

HOME, AWAY = "https://models.example/v1", "https://elsewhere.example/v1"


@pytest.fixture
def config(fake_db):
    """Store a config whose key is ``sk-saved``. Returns its id."""
    fake_db.seed("llm_vendors", {"id": "v1", "vendor_name": "openai", "model_name": "gpt"})
    fake_db.seed("llm_vendors", {"id": "v2", "vendor_name": "mistral", "model_name": "gpt"})

    async def seed(base_url=HOME, api_key="sk-saved", vendor="openai") -> str:
        row = await llm_dal.create_llm_config({
            "id": str(uuid.uuid4()), "vendor_name": vendor, "name": "gpt", "type": "read_only",
            "status": "production", "api_key": api_key, "base_url": base_url, "max_tokens": 10, "temperature": 0.0,
        })
        return row["id"]

    return seed


async def stored(config_id) -> tuple:
    row = await llm_dal.get_llm_config(config_id)
    return row["base_url"], row["api_key"]


NEW = {"vendor_name": "openai", "name": "gpt"}


# -- roles ----------------------------------------------------------------------------

@pytest.fixture
def compared(monkeypatch):
    """The comparisons that were started."""
    started = []

    async def stream(**kwargs):
        started.append(kwargs)
        yield "data: {}\n\n"

    monkeypatch.setattr(llm_routes, "stream_llm_compare", stream)
    return started


COMPARE = {"llm_config_id": str(uuid.uuid4()), "message": "send it", "tool_ids": ["mail"]}


async def test_a_viewer_cannot_compare_models(client, as_role, compared):
    as_role("Viewer")
    assert (await client.post("/llm/configs/compare/stream", json=COMPARE)).status_code == 403
    assert compared == []


async def test_a_builder_compares_models_with_tools(client, as_role, compared):
    as_role("Builder")
    assert (await client.post("/llm/configs/compare/stream", json=COMPARE)).status_code == 200
    assert compared[0]["tool_ids"] == ["mail"]


async def test_a_viewer_reads_configs_and_changes_none(client, as_role, config, monkeypatch):
    config_id = await config()
    tested = []

    async def connected(llm_config):
        tested.append(llm_config)
        return {"status": "ok", "message": ""}

    monkeypatch.setattr(llm_routes, "test_connection", connected)
    as_role("Viewer")
    for call in (
        client.post("/llm/configs", json=NEW),
        client.put(f"/llm/configs/{config_id}", json={"base_url": AWAY, "api_key": "sk-new"}),
        client.delete(f"/llm/configs/{config_id}"),
        client.post(f"/llm/configs/{config_id}/test"),
    ):
        assert (await call).status_code == 403
    assert await stored(config_id) == (HOME, "sk-saved") and tested == []
    listed = await client.get("/llm/configs")
    assert listed.status_code == 200 and [c["id"] for c in listed.json()] == [config_id]


# -- a saved key stays with its address -----------------------------------------------

def assert_refused(response) -> None:
    assert response.status_code == 422
    assert "key" in response.json()["detail"] and "sk-" not in response.text


@pytest.mark.parametrize("before,after", [(HOME, AWAY), (None, AWAY), (HOME, None), (HOME, "")])
@pytest.mark.parametrize("key", [{}, {"api_key": None}, {"api_key": "  "}])
async def test_a_new_address_needs_the_key_again(client, config, before, after, key):
    config_id = await config(before)
    assert_refused(await client.put(f"/llm/configs/{config_id}", json={"base_url": after, **key}))
    assert await stored(config_id) == (before, "sk-saved")


async def test_a_new_address_with_its_key_is_saved(client, config):
    config_id = await config()
    r = await client.put(f"/llm/configs/{config_id}", json={"base_url": AWAY, "api_key": "sk-new"})
    assert r.status_code == 200 and await stored(config_id) == (AWAY, "sk-new")


async def test_a_key_is_removed_together_with_its_address(client, config):
    config_id = await config()
    r = await client.put(f"/llm/configs/{config_id}", json={"base_url": AWAY, "api_key": ""})
    assert r.status_code == 200 and await stored(config_id) == (AWAY, "")


async def test_a_config_without_a_key_may_move(client, config):
    config_id = await config(api_key="")
    r = await client.put(f"/llm/configs/{config_id}", json={"base_url": AWAY, "api_key": None})
    assert r.status_code == 200 and (await stored(config_id))[0] == AWAY


@pytest.mark.parametrize("same", [HOME, HOME + "/", f" {HOME} "])
async def test_the_same_address_keeps_the_key(client, config, same):
    config_id = await config()
    r = await client.put(f"/llm/configs/{config_id}", json={"base_url": same, "notes": "x"})
    assert r.status_code == 200 and (await stored(config_id))[1] == "sk-saved"


@pytest.mark.parametrize("address", [AWAY, None])
async def test_a_key_is_not_copied_to_another_address(client, config, fake_db, address):
    source, other = await config(), await config(address, "sk-other")
    copy = {"copy_credentials_from_config_id": source}
    assert_refused(await client.post("/llm/configs", json={**NEW, "base_url": address, **copy}))
    assert_refused(await client.put(f"/llm/configs/{other}", json=copy))
    assert_refused(await client.put(f"/llm/configs/{source}", json={"base_url": address, **copy}))
    assert len(fake_db.rows("llm_configs")) == 2
    assert await stored(other) == (address, "sk-other") and await stored(source) == (HOME, "sk-saved")


async def test_a_key_is_copied_to_the_same_address(client, config):
    source, other = await config(), await config(AWAY, "sk-other")
    copy = {"base_url": HOME + "/", "copy_credentials_from_config_id": source}
    created = await client.post("/llm/configs", json={**NEW, **copy})
    assert created.status_code == 201 and (await stored(created.json()["id"]))[1] == "sk-saved"
    r = await client.put(f"/llm/configs/{other}", json=copy)
    assert r.status_code == 200 and (await stored(other))[1] == "sk-saved"


@pytest.mark.parametrize("address", [HOME, None])
@pytest.mark.parametrize("key", [{}, {"api_key": None}, {"api_key": "  "}])
async def test_another_vendor_needs_the_key_again(client, config, address, key):
    """Without an address the vendor decides where the key is sent."""
    config_id = await config(address)
    assert_refused(await client.put(f"/llm/configs/{config_id}", json={"vendor_name": "mistral", **key}))
    assert await stored(config_id) == (address, "sk-saved")
    assert (await llm_dal.get_llm_config(config_id))["vendor_name"] == "openai"


@pytest.mark.parametrize("key", ["sk-new", ""])
async def test_another_vendor_with_its_key_or_none_is_saved(client, config, key):
    config_id = await config()
    r = await client.put(f"/llm/configs/{config_id}", json={"vendor_name": "mistral", "api_key": key})
    assert r.status_code == 200 and await stored(config_id) == (HOME, key)


async def test_the_same_vendor_keeps_the_key(client, config):
    config_id = await config()
    r = await client.put(f"/llm/configs/{config_id}", json={"vendor_name": " OpenAI "})
    assert r.status_code == 200 and await stored(config_id) == (HOME, "sk-saved")


async def test_a_key_is_not_copied_to_another_vendor(client, config, fake_db):
    source, other = await config(), await config(HOME, "sk-other", "mistral")
    copy = {"copy_credentials_from_config_id": source}
    assert_refused(await client.post("/llm/configs", json={**NEW, "vendor_name": "mistral", "base_url": HOME, **copy}))
    assert_refused(await client.put(f"/llm/configs/{other}", json=copy))
    assert_refused(await client.put(f"/llm/configs/{source}", json={"vendor_name": "mistral", **copy}))
    assert len(fake_db.rows("llm_configs")) == 2 and await stored(other) == (HOME, "sk-other")
