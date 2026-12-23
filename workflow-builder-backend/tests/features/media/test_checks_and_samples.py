"""The test of an image or a video config costs nothing, and the sample is one image at the least cost."""

import base64
import uuid

import httpx
import pytest

from tests.features.llm.litellm_kit import answers, says
from tests.features.media.openrouter_kit import FLUX, FLUX_VIDEO, GEMINI, JPEG, drawn


@pytest.fixture
def config(fake_db):
    def seed(name: str, kind: str, vendor: str = "openrouter", **more) -> str:
        config_id = str(uuid.uuid4())
        fake_db.seed("llm_configs", {
            "id": config_id, "vendor_name": vendor, "name": name, "type": kind, "status": "production", "api_key": "sk-own",
            "base_url": None, "max_tokens": 10, "temperature": 0.0, **more,
        })
        return config_id

    return seed


@pytest.mark.parametrize(("name", "kind"), [(FLUX, "image_generation"), (FLUX_VIDEO, "video"), (GEMINI, "image_generation")])
async def test_the_test_makes_nothing(client, openrouter, config, name, kind):
    r = await client.post(f"/llm/configs/{config(name, kind)}/test")
    assert (r.status_code, r.json()["message"]) == (200, "The key works and the model exists. Nothing was generated.")
    assert openrouter.keys == [("https://openrouter.ai/api/v1/key", "Bearer sk-own")] and openrouter.paid == []


async def test_an_old_config_of_a_video_model_is_tested_as_one(client, openrouter, config, fake_db):
    fake_db.seed("llm_vendors", {"id": "v", "vendor_name": "openrouter", "model_name": FLUX_VIDEO, "modality": "video"})
    r = await client.post(f"/llm/configs/{config(FLUX_VIDEO, 'read_only')}/test")
    assert r.status_code == 200 and "Nothing was generated" in r.json()["message"]


@pytest.mark.parametrize(("status", "down", "name", "words"), [
    (401, False, FLUX, "API key"), (500, False, FLUX, "has a problem"), (302, False, FLUX, "has a problem"),
    (200, False, "maker/none", "no image model 'maker/none'"), (200, False, FLUX_VIDEO, "no image model"),
    (200, True, FLUX, "The key works, but the list"),
])
async def test_it_says_what_is_wrong(client, openrouter, config, status, down, name, words):
    openrouter.key_status, openrouter.lists_down = status, down
    r = await client.post(f"/llm/configs/{config(name, 'image_generation')}/test")
    assert r.status_code == 502 and words in r.json()["detail"] and "sk-own" not in r.text


async def test_the_key_is_checked_where_it_belongs(client, openrouter, config, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-server")
    await client.post(f"/llm/configs/{config(FLUX, 'image_generation', api_key='', base_url='https://proxy.example/v1')}/test")
    assert openrouter.keys == [("https://proxy.example/v1/key", "Bearer none")]


async def test_a_sample_is_one_cheap_image(client, openrouter, config, fake_db):
    openrouter.answer = drawn(JPEG, None)
    r = await client.post(f"/llm/configs/{config(FLUX, 'image_generation')}/sample")
    assert r.status_code == 200, r.text
    assert r.json()["image"] == f"data:image/jpeg;base64,{base64.b64encode(JPEG).decode()}"
    assert r.json()["cost_usd"] == 0.01125 and r.json()["latency_ms"] >= 0
    [body] = openrouter.bodies
    assert (body["resolution"], body["quality"]) == ("1K", "low")
    [line] = [row for row in fake_db.rows("logger_activity") if row["event_type"] == "llm_response"]
    assert (line["source"], line["total_cost"]) == ("connection_test", 0.01125)


async def test_a_cost_that_nobody_says_is_not_zero(client, openrouter, config):
    openrouter.answer = drawn(cost=None)
    r = await client.post(f"/llm/configs/{config(FLUX, 'image_generation')}/sample")
    assert r.json()["cost_usd"] is None


@pytest.mark.parametrize(("price", "charged", "cost"), [(0, None, 0), (None, 0, 0), (0.04, None, 0.04), (None, None, None)])
async def test_a_free_image_costs_nothing_and_an_unknown_price_is_none(client, openrouter, config, fake_db, price, charged, cost):
    fake_db.seed("llm_vendors", {"id": "v", "vendor_name": "openrouter", "model_name": FLUX, "modality": "image", "price_per_unit": price})
    openrouter.answer = drawn(cost=charged)
    r = await client.post(f"/llm/configs/{config(FLUX, 'image_generation')}/sample")
    assert (r.status_code, r.json()["cost_usd"]) == (200, cost)


@pytest.mark.parametrize(("name", "down", "words"), [
    (FLUX, True, "The list of image models cannot be read now, so the cheapest options are not known. Please try again later."),
    ("maker/new", False, "is not in the list of image models"),
])
async def test_no_sample_is_paid_when_the_cheapest_options_are_not_known(client, openrouter, config, name, down, words):
    openrouter.lists_down = down
    r = await client.post(f"/llm/configs/{config(name, 'image_generation')}/sample")
    assert r.status_code == 422 and words in r.json()["detail"] and openrouter.paid == []


@pytest.mark.parametrize("answer", [402, httpx.ReadTimeout("sk-own"), {"data": []}])
async def test_a_sample_that_fails_says_why_and_is_asked_once(client, openrouter, config, answer):
    openrouter.answer = answer
    r = await client.post(f"/llm/configs/{config(FLUX, 'image_generation')}/sample")
    assert r.status_code == 422 and r.json()["detail"].startswith("No image was made. ") and "sk-own" not in r.text
    assert len(openrouter.paid) == 1


async def test_only_an_image_model_makes_one(client, openrouter, config, monkeypatch):
    chats = answers(monkeypatch, says("Hi"))
    for name, kind in ((FLUX_VIDEO, "video"), ("openai/gpt-4o", "read_only")):
        r = await client.post(f"/llm/configs/{config(name, kind)}/sample")
        assert r.status_code == 422 and "Only an image model" in r.json()["detail"]
    r = await client.post(f"/llm/configs/{config(GEMINI, 'image_generation')}/sample")
    assert r.status_code == 422 and "answered without an image" in r.json()["detail"]
    assert openrouter.paid == [] and len(chats) == 1
    assert chats[0]["extra_body"]["image_config"]["image_size"] == "1K"


async def test_only_a_builder_pays_for_one(client, as_role, openrouter, config):
    config_id = config(FLUX, "image_generation")
    as_role("Viewer")
    assert (await client.post(f"/llm/configs/{config_id}/sample")).status_code == 403
    assert openrouter.paid == []


async def test_an_unknown_config_has_none(client, openrouter, fake_db):
    assert (await client.post(f"/llm/configs/{uuid.uuid4()}/sample")).status_code == 404
