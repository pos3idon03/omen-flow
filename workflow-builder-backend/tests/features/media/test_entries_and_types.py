"""The modality of an entry of the LLM vendors, and the types that its LLM configs may have."""

import uuid

import pytest

from tests.features.media.openrouter_kit import FLUX, FLUX_VIDEO, GEMINI

TOKENS = {"input_cost_per_million_tokens": 1, "output_cost_per_million_tokens": 2}


@pytest.fixture
def entry(client, openrouter, fake_db):
    async def create(modality: str, model: str, **more) -> dict:
        r = await client.post("/llm/vendors", json={"vendor_name": "openrouter", "model_name": model, "modality": modality, **more})
        assert r.status_code == 201, r.text
        return r.json()

    return create


async def test_an_image_model_needs_no_token_prices(entry, client):
    made = await entry("image", FLUX, price_per_unit=0.04)
    assert (made["modality"], made["price_per_unit"], made["allowed_types"]) == ("image", 0.04, ["image_generation"])
    assert made["input_cost_per_million_tokens"] == made["output_cost_per_million_tokens"] == 0
    [listed] = (await client.get("/llm/vendors")).json()
    assert listed == made


@pytest.mark.parametrize("body", [{}, {"modality": "chat"}, {"modality": "embedding", "input_cost_per_million_tokens": 1}])
async def test_a_model_that_is_paid_by_the_token_does(client, fake_db, body):
    r = await client.post("/llm/vendors", json={"vendor_name": "openai", "model_name": "gpt", **body})
    assert r.status_code == 422 and "are required" in r.text


async def test_an_entry_without_a_modality_is_a_chat_model(client, fake_db):
    r = await client.post("/llm/vendors", json={"vendor_name": "openai", "model_name": "gpt", **TOKENS})
    assert (r.json()["modality"], r.json()["price_per_unit"]) == ("chat", None)


async def test_the_modality_and_the_price_can_be_changed(entry, client):
    made = await entry("image", FLUX, price_per_unit=0.04)
    changed = await client.put(f"/llm/vendors/{made['id']}", json={"modality": "video"})
    assert (changed.json()["modality"], changed.json()["price_per_unit"]) == ("video", 0.04)
    assert (await client.put(f"/llm/vendors/{made['id']}", json={"price_per_unit": None})).json()["price_per_unit"] is None


async def test_an_image_model_becomes_a_chat_model_only_with_token_prices(entry, client):
    path = f"/llm/vendors/{(await entry('image', FLUX))['id']}"
    refused = await client.put(path, json={"modality": "chat"})
    assert refused.status_code == 422 and "are required" in refused.json()["detail"]
    assert (await client.put(path, json={"modality": "chat", **TOKENS})).json()["modality"] == "chat"


@pytest.mark.parametrize("bad", [{"modality": "smell"}, {"price_per_unit": -1}, {"price_per_unit": 1e9}])
async def test_nonsense_is_refused(client, fake_db, bad):
    body = {"vendor_name": "openai", "model_name": "gpt", **TOKENS, **bad}
    assert (await client.post("/llm/vendors", json=body)).status_code == 422


def config(model: str, kind: str, **more) -> dict:
    return {"vendor_name": "openrouter", "name": model, "type": kind, "api_key": "sk-own", **more}


@pytest.mark.parametrize(("modality", "model", "kind", "ok"), [
    ("video", FLUX_VIDEO, "video", True), ("video", FLUX_VIDEO, "read_only", False), ("video", FLUX_VIDEO, "image_generation", False),
    ("image", FLUX, "image_generation", True), ("image", FLUX, "vision", False),
    ("image", GEMINI, "vision", True), ("image", GEMINI, "image_generation", True), ("image", GEMINI, "video", False),
])
async def test_a_config_has_a_type_of_its_model(entry, client, modality, model, kind, ok):
    await entry(modality, model)
    r = await client.post("/llm/configs", json=config(model, kind))
    assert r.status_code == (201 if ok else 422), r.text
    if not ok:
        assert f"'{modality}'" in r.json()["detail"] and "its type can only be" in r.json()["detail"]


@pytest.mark.parametrize(("model", "down"), [(FLUX, True), ("maker/new", False)])
async def test_a_chat_type_is_not_refused_while_nobody_knows_what_the_model_can_do(entry, client, openrouter, model, down):
    openrouter.lists_down = down
    assert (await entry("image", model))["allowed_types"][:2] == ["image_generation", "read_only"]
    assert (await client.post("/llm/configs", json=config(model, "vision"))).status_code == 201
    assert (await client.post("/llm/configs", json=config(model, "video"))).status_code == 422


@pytest.mark.parametrize(("vendor", "modality", "free"), [
    ("openrouter", "image", True), ("openrouter", "video", True), ("openrouter", "chat", False), ("openai", "image", False),
])
async def test_an_entry_says_whether_its_test_is_free(client, openrouter, fake_db, vendor, modality, free):
    body = {"vendor_name": vendor, "model_name": "maker/m", "modality": modality, **TOKENS}
    assert (await client.post("/llm/vendors", json=body)).json()["free_test"] is free
    assert [entry["free_test"] for entry in (await client.get("/llm/vendors")).json()] == [free]


async def test_a_config_of_an_image_model_needs_no_chat_settings(entry, client):
    await entry("image", FLUX)
    made = (await client.post("/llm/configs", json=config(FLUX, "image_generation"))).json()
    assert made["max_tokens"] > 0 and made["temperature"] >= 0


async def test_an_old_config_with_another_type_stays_usable(entry, client, fake_db):
    """Only a new type or a new model is checked."""
    await entry("video", FLUX_VIDEO)
    await entry("image", FLUX)
    config_id = str(uuid.uuid4())
    fake_db.seed("llm_configs", {
        "id": config_id, "vendor_name": "openrouter", "name": FLUX_VIDEO, "type": "read_only", "status": "production",
        "api_key": "", "base_url": None, "max_tokens": 10, "temperature": 0.0,
    })

    async def put(**body) -> int:
        return (await client.put(f"/llm/configs/{config_id}", json=body)).status_code

    assert await put(notes="mine", type="read_only", name=FLUX_VIDEO, vendor_name="openrouter") == 200
    assert await put(type="vision") == 422
    assert await put(name=FLUX) == 422
    assert await put(type="video") == 200
    assert await put(name=FLUX, type="image_generation") == 200


@pytest.mark.parametrize("field", ["primary_llm_config_id", "secondary_llm_config_id", "tertiary_llm_config_id"])
@pytest.mark.parametrize(("modality", "model", "kind"), [("image", FLUX, "image_generation"), ("video", FLUX_VIDEO, "video")])
async def test_the_settings_and_the_comparison_take_no_such_model(entry, client, field, modality, model, kind):
    await entry(modality, model)
    config_id = (await client.post("/llm/configs", json=config(model, kind))).json()["id"]
    refused = await client.put("/settings", json={field: config_id})
    assert refused.status_code == 400 and "only accept chat-compatible models" in refused.json()["detail"]
    compared = await client.post("/llm/configs/compare/stream", json={"llm_config_id": config_id, "message": "Hi"})
    assert f"'{model}' makes {modality}s, so it cannot be compared here." in compared.text
