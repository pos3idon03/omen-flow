"""An agent with an image model of OpenRouter: what is sent, what it costs, and what the person reads when it fails."""

import uuid

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.dal import llm_dal
from app.features.workflow import llm_provider
from app.graph.nodes.agent_node import llm_setup
from app.utils.errors import ImageNotMadeError
from tests.features.media.openrouter_kit import FLUX, FLUX_VIDEO, GEMINI, GPT_IMAGE, JPEG, LINK, PNG, VECTOR, drawn

def said(result: dict) -> str:
    return result["messages"][-1].content


# -- what is sent ---------------------------------------------------------------------


async def test_a_request_is_drawn_with_the_cheapest_options(openrouter, ask, save, stored):
    result = await ask(await save())
    assert openrouter.bodies == [{
        "model": FLUX, "prompt": "Draw a red bicycle",
        "resolution": "1K", "aspect_ratio": "auto", "quality": "low", "output_format": "jpeg",
    }]
    [request] = openrouter.paid
    assert str(request.url) == "https://openrouter.ai/api/v1/images" and request.headers["authorization"] == "Bearer sk-own"
    assert LINK in said(result) and ask.chats == [] and result["actions"] == ["Painter:success"]
    assert [image for image, *_ in stored] == [PNG]


async def test_the_options_of_the_agent_are_sent(openrouter, ask, save):
    await ask(await save(), media_options={"resolution": "4K", "quality": "high", "aspect_ratio": "16:9"})
    assert openrouter.bodies[0].items() >= {"resolution": "4K", "quality": "high", "aspect_ratio": "16:9", "output_format": "jpeg"}.items()


async def test_a_jpeg_is_stored_as_one(openrouter, ask, save, stored):
    openrouter.answer = drawn(JPEG, "image/png")  # what it is, and not what is said about it
    await ask(await save())
    assert stored == [(JPEG, "generated_image.jpg", "image/jpeg")]


@pytest.mark.parametrize("name", ["black-forest-labs/flux-9", "openrouter/black-forest-labs/flux-3-1-image"])
async def test_the_type_of_the_config_decides_and_not_the_name(openrouter, ask, save, name):
    openrouter.lists_down = True
    await ask(await save(name), media_options={"resolution": "2K"})
    assert openrouter.bodies == [
        {"model": name.removeprefix("openrouter/"), "prompt": "Draw a red bicycle", "resolution": "2K"},
    ], "without the list only what was chosen is sent"


async def test_a_config_from_before_with_a_chat_type_is_told_by_the_list(openrouter, ask, save):
    await ask(await save(FLUX, "read_only"))
    assert len(openrouter.paid) == 1 and ask.chats == []


async def test_a_model_that_also_writes_draws_in_its_chat(openrouter, ask, save):
    await ask(await save(GEMINI))
    assert openrouter.paid == [] and ask.chats[0]["model"] == f"openrouter/{GEMINI}"
    assert "extra_body" not in ask.chats[0]


async def test_with_the_options_of_the_agent(openrouter, ask, save):
    await ask(await save(GEMINI), media_options={"resolution": "2K", "aspect_ratio": "16:9"})
    assert ask.chats[0]["extra_body"] == {"image_config": {"image_size": "2K", "aspect_ratio": "16:9"}}


async def test_the_task_of_the_plan_is_drawn_and_not_the_request_before_it(openrouter, ask, save):
    state = {
        "agent_instructions": {"painter": "Draw the cat"}, "invocations": {"painter": 1}, "current_turn": 1,
        "plan": [{"agent_name": "Painter", "task": "Draw the dog"}, {"agent_name": "Painter", "task": "Draw the cat"}],
        "active_steps": {"v": 1, "items": [1]}, "step_index": 1,
    }
    await ask(await save(), messages=[HumanMessage("Draw a dog and a cat")], state=state, graph_name="painter")
    assert openrouter.bodies[0]["prompt"] == "Draw the cat"


async def test_a_team_or_a_plan_does_not_let_it_draw_more_than_once(openrouter, ask, save):
    for mode in ("plan_execute", "crew", "debate", "deep_agent", "code_exec"):
        openrouter.paid.clear()
        result = await ask(await save(), execution_mode=mode)
        assert len(openrouter.paid) == 1 and LINK in said(result), mode
    assert ask.chats == []


async def test_personal_data_does_not_leave(openrouter, ask, save):
    guard = {"enabled": True, "pii_types": ["email"], "strategy": "redact", "apply_to_input": True, "apply_to_output": True}
    await ask(await save(), "Draw ann@example.com on a sign", pii_guard_config=guard)
    assert len(openrouter.paid) == 1 and "ann@example.com" not in str(openrouter.bodies)


# -- where the key goes ----------------------------------------------------------------


async def test_a_key_stays_at_its_own_address(openrouter, ask, save):
    await ask(await save(base_url="https://proxy.example/v1/"))
    [request] = openrouter.paid
    assert (str(request.url), request.headers["authorization"]) == ("https://proxy.example/v1/images", "Bearer sk-own")


async def test_the_key_of_this_server_goes_only_to_openrouter(openrouter, ask, save, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-server")
    await ask(await save(api_key=""))
    await ask(await save(api_key="", base_url="https://proxy.example/v1"))
    first, second = openrouter.paid
    assert (first.url.host, first.headers["authorization"]) == ("openrouter.ai", "Bearer sk-server")
    assert second.url.host == "proxy.example" and "sk-server" not in second.headers["authorization"]


# -- the cost ---------------------------------------------------------------------------


def costs(fake_db) -> list[tuple]:
    return [(row["model_name"], row["total_cost"]) for row in fake_db.rows("logger_activity") if row["event_type"] == "llm_response"]


def entry(fake_db, vendor: str, name: str, **more) -> None:
    fake_db.seed("llm_vendors", {
        "id": str(uuid.uuid4()), "vendor_name": vendor, "model_name": name, "modality": "image",
        "input_cost_per_million_tokens": 0, "output_cost_per_million_tokens": 0, "price_per_unit": None, **more,
    })


async def test_what_openrouter_charged_is_recorded(openrouter, ask, save, fake_db):
    entry(fake_db, "openrouter", FLUX, price_per_unit=9)
    await ask(await save())
    assert costs(fake_db) == [("flux-3-1-image", 0.01125)]


async def test_or_else_the_price_that_was_entered(openrouter, ask, save, fake_db):
    entry(fake_db, "openrouter", FLUX, price_per_unit=0.04)
    openrouter.answer = drawn(cost=None)
    openrouter.answer["data"] *= 2
    await ask(await save())
    assert costs(fake_db) == [("flux-3-1-image", 0.08)]


# -- when it fails -----------------------------------------------------------------------


@pytest.mark.parametrize(("answer", "words"), [
    (400, "refused"), (401, "API key"), (402, "spending limit"), (403, "refused"), (404, "does not know"),
    (429, "too many requests"), (500, "has a problem"), (502, "has a problem"),
    (httpx.ConnectError("sk-own"), "cannot be reached"), (httpx.ReadTimeout("sk-own"), "may have been charged"),
    ({"data": []}, "may have been charged"), ({"data": [{"b64_json": "!!"}]}, "may have been charged"), ({}, "may have been charged"),
    (drawn(b"<svg onload=alert(1)>", "image/png"), "may have been charged"), ({"data": "x", "usage": []}, "may have been charged"),
])
async def test_the_person_reads_why_and_nothing_is_asked_twice(openrouter, ask, save, answer, words):
    openrouter.answer = answer
    result = await ask(await save())
    assert said(result).startswith("No image was made. ") and words in said(result)
    assert "secret" not in said(result) and "sk-own" not in said(result)
    assert len(openrouter.paid) == 1 and ask.chats == [], "no chat model answers in its place"
    assert result["actions"][0].startswith("Painter:failure")


@pytest.mark.parametrize(("model", "options", "words"), [
    (FLUX, {"resolution": "8K"}, "does not offer resolution '8K'"), (FLUX, {"duration": 5}, "does not offer duration '5'"),
    (GPT_IMAGE, {"resolution": "1K"}, "does not offer resolution '1K'"), (VECTOR, {}, "vector files"),
])
async def test_what_a_model_does_not_offer_is_refused_before_it_is_paid(openrouter, ask, save, model, options, words):
    result = await ask(await save(model), media_options=options)
    assert words in said(result)
    assert openrouter.paid == [] and ask.chats == []


async def test_a_slow_image_has_an_end(openrouter, ask, save, monkeypatch):
    import asyncio

    from app.utils.llm_compat import openrouter_image

    async def never(request):
        openrouter.paid.append(request)
        await asyncio.sleep(60)

    monkeypatch.setattr(openrouter_image, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(never)))
    monkeypatch.setattr(openrouter_image, "TIMEOUT_SECONDS", 0.05)
    async with asyncio.timeout(5):
        assert "may have been charged" in said(await ask(await save()))
    assert len(openrouter.paid) == 1


async def test_another_way_to_draw_has_no_options(ask, save, monkeypatch):
    drawings = []

    async def draw(**kwargs):
        drawings.append(kwargs)

    monkeypatch.setattr("litellm.aimage_generation", draw)
    with pytest.raises(ImageNotMadeError, match="does not offer resolution '1K'"):
        await ask(await save("gpt-image-1", vendor="openai"), media_options={"resolution": "1K"})
    assert drawings == []


async def test_what_a_chat_does_not_offer_is_refused_when_the_agent_is_built(openrouter, ask, save):
    with pytest.raises(ImageNotMadeError, match="does not offer quality 'high'"):
        await ask(await save(GEMINI), media_options={"quality": "high"})
    assert ask.chats == []


# -- video -------------------------------------------------------------------------------

NO_VIDEO = "A video model cannot be used here."


async def test_only_an_agent_uses_a_video_model(save, fake_db, openrouter):
    config = {"config_id": await save(FLUX_VIDEO, "video")}
    with pytest.raises(llm_provider.VideoModelError, match=NO_VIDEO):
        await llm_provider.model_in_use(config)
    with pytest.raises(llm_provider.VideoModelError):
        await llm_provider.build_llm_from_config_row(config)
    assert (await llm_provider.model_in_use(config, may_make_media=True))["type"] == "video"
    entry(fake_db, "openrouter", FLUX_VIDEO, modality="video")
    older = {"config_id": await save(FLUX_VIDEO, "read_only")}
    assert (await llm_provider.model_in_use(older, may_make_media=True))["type"] == "video"


async def test_a_video_model_of_another_vendor_says_so(ask, save):
    with pytest.raises(llm_provider.VideoModelError, match=NO_VIDEO):
        await ask(await save("sora-2", "video", vendor="openai"))
    assert ask.chats == []


async def test_the_key_is_in_no_repr(openrouter, save):
    row = await llm_dal.get_llm_config(await save())
    assert "sk-own" not in repr(await llm_setup.build_llm(row, makes_media=True))


async def test_a_nudge_is_never_the_prompt():
    from app.utils.llm_compat.openai_image import image_prompt

    assert image_prompt([HumanMessage("[Supervisor Task] A cat"), AIMessage("x"), HumanMessage("SYSTEM ERROR: no")]) == "A cat"


def test_the_supervisor_knows_that_the_agent_draws_whatever_its_model_is_called():
    from app.graph.nodes.supervisor_node.prompt import _format_manifest_markdown

    assert "IMAGE GENERATION (recraft/recraft-v4)" in _format_manifest_markdown(
        [{"name": "Painter", "llm_model": "recraft/recraft-v4", "makes_images": "yes"}],
    )


async def test_an_older_chat_type_is_corrected_by_the_llm_vendors(openrouter, ask, save, fake_db):
    entry(fake_db, "openrouter", "recraft/recraft-v4")
    await ask(await save("recraft/recraft-v4", "read_only"))
    assert [body["model"] for body in openrouter.bodies] == ["recraft/recraft-v4"] and ask.chats == []


@pytest.mark.parametrize("down", [False, True])
async def test_but_not_for_a_model_that_can_chat(openrouter, save, fake_db, down):
    entry(fake_db, "openrouter", GEMINI)
    openrouter.lists_down = down
    assert (await llm_provider.model_in_use({"config_id": await save(GEMINI, "vision")}))["name"] == GEMINI
