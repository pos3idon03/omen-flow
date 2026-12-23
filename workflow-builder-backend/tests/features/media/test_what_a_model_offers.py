"""What the form of the LLM vendors is told about a model, from the lists that OpenRouter really sent."""

import copy

import pytest

from app.features.llm_vendor import model_info
from app.features.settings.settings_manager import NON_CHAT_TYPES
from app.models.enums import LLMType
from tests.features.media.openrouter_kit import FLUX, FLUX_VIDEO, GEMINI, GPT_IMAGE, VECTOR

CHAT_TYPES = model_info._CHAT_TYPES


@pytest.fixture
def info(client):
    async def ask(modality: str, model: str, vendor: str = "openrouter") -> dict:
        r = await client.get(
            "/llm/vendors/model-info", params={"vendor_name": vendor, "modality": modality, "model_name": model},
        )
        assert r.status_code == 200, r.text
        return r.json()

    return ask


def test_every_type_of_a_config_belongs_to_a_modality():
    assert {kind for kinds in model_info._TYPES.values() for kind in kinds} == {kind.value for kind in LLMType}
    assert set(CHAT_TYPES) == {kind.value for kind in LLMType} - NON_CHAT_TYPES


async def test_the_format_of_the_file_is_not_offered_where_it_cannot_be_chosen(openrouter, info):
    """It is asked in its chat, which has no such option."""
    assert "output_format" not in options(await info("image", GEMINI))


def options(told: dict) -> dict:
    return {option["name"]: option for option in told["options"]}


def prices(told: dict) -> dict:
    return {tuple(sorted(price["when"].items())): price["usd"] for price in told["prices"]}


async def test_an_image_model_has_options_whose_defaults_are_the_cheapest(openrouter, info):
    told = await info("image", FLUX)
    assert (told["found"], told["actual_modality"], told["allowed_types"]) == (True, "image", ["image_generation"])
    assert {name: option["default"] for name, option in options(told).items()} == {
        "resolution": "1K", "aspect_ratio": "auto", "quality": "low", "output_format": "jpeg",
    }
    assert options(told)["resolution"]["values"] == ["1K", "1.5K", "2K", "2.5K", "3.5K", "4K"]


async def test_each_price_of_an_image_says_for_what(openrouter, info):
    told = await info("image", FLUX)
    found = prices(told)
    assert len(found) == 12 and {price["unit"] for price in told["prices"]} == {"image"}
    assert found[(("quality", "low"), ("resolution", "1K"))] == 0.01125
    assert found[(("quality", "high"), ("resolution", "3.5K"))] == 0.15225
    assert told["input_cost_per_million_tokens"] is None


@pytest.mark.parametrize(("model", "expected"), [
    ("recraft/recraft-v4", {(): 0.04}),
    ("sourceful/riverflow-v2.7-pro", {(("resolution", "1K"),): 0.13, (("resolution", "2K"),): 0.15, (("resolution", "4K"),): 0.17}),
    ("x-ai/grok-imagine-image-2.0", {
        (("quality", "low"), ("resolution", "1K")): 0.04, (("quality", "low"), ("resolution", "2K")): 0.06,
        (("quality", "medium"), ("resolution", "1K")): 0.06, (("quality", "medium"), ("resolution", "2K")): 0.08,
    }),
    (GPT_IMAGE, {}),  # by the token
    ("bytedance-seed/seedream-5-5", {}),  # "high_resolution" is none of its values
])
async def test_a_price_is_told_only_when_it_is_certain(openrouter, info, model, expected):
    assert prices(await info("image", model)) == expected


async def test_a_quality_that_the_provider_chooses_is_not_the_cheapest(openrouter, info):
    assert options(await info("image", GPT_IMAGE))["quality"] == {
        "name": "quality", "values": ["auto", "low", "medium", "high"], "default": "low",
    }


async def test_a_model_that_also_writes_may_become_a_chat_model(openrouter, info):
    told = await info("image", GEMINI)
    assert told["allowed_types"][0] == "image_generation" and "vision" in told["allowed_types"]
    assert told["actual_modality"] == "image"
    assert (await info("chat", GEMINI))["actual_modality"] == "chat"


async def test_vector_files_are_not_offered(openrouter, info):
    assert "output_format" not in options(await info("image", VECTOR))


async def test_a_video_model(openrouter, info):
    told = await info("video", FLUX_VIDEO)
    assert (told["found"], told["actual_modality"], told["allowed_types"]) == (True, "video", ["video"])
    assert {name: option["default"] for name, option in options(told).items()} == {
        "resolution": "720p", "aspect_ratio": "1:1", "quality": "low", "duration": 5,
    }, "it always makes sound, so that is no choice"
    assert options(await info("video", "google/veo-3.1-fast"))["generate_audio"]["values"] == [False, True]
    assert {price["unit"] for price in told["prices"]} == {"second"}
    assert prices(told)[(("quality", "low"), ("resolution", "720p"))] == 0.10
    assert prices(told)[(("quality", "high"), ("resolution", "4K"))] == 0.41


async def test_the_price_of_a_video_that_is_sent_in_is_not_of_what_is_made(openrouter, info):
    """The prices of alibaba/happywan, wan-3.0 and wan-3.0-prime have this form."""
    model = {
        "id": "alibaba/happywan", "supported_resolutions": ["480p", "1080p"], "supported_durations": [2, 3], "generate_audio": True,
        "pricing_skus": {
            "duration_seconds_480p": "0.05", "duration_seconds_1080p": "0.2",
            "input_video_seconds_480p": "0.04", "input_video_seconds_1080p": "0.3",
        },
    }
    openrouter.lists = {**openrouter.lists, "videos/models": {"data": [model]}}
    assert prices(await info("video", model["id"])) == {(("resolution", "480p"),): 0.05, (("resolution", "1080p"),): 0.2}


@pytest.mark.parametrize(("model", "some"), [
    ("google/veo-3.1-fast", {
        (("generate_audio", True), ("resolution", "720p")): 0.10, (("generate_audio", True), ("resolution", "1080p")): 0.12,
        (("generate_audio", False), ("resolution", "4K")): 0.25,
    }),
    ("google/gemini-omni-1.2-flash", {(("resolution", "360p"),): 0.023172, (("resolution", "1080p"),): 0.104256}),
    ("minimax/hailuo-3", {(): 0.13}),
    ("x-ai/grok-imagine-video", {(("resolution", "480p"),): 0.05, (("resolution", "720p"),): 0.07}),
])
async def test_the_price_of_a_second_of_video(openrouter, info, model, some):
    found = prices(await info("video", model))
    assert found | some == found


@pytest.mark.parametrize("model", ["bytedance/seedance-2.5", "runway/aleph-2"])  # by the token; with a least price
async def test_a_price_of_video_that_is_not_clear_is_not_told(openrouter, info, model):
    assert prices(await info("video", model)) == {}


async def test_a_length_that_the_provider_chooses_is_no_number_to_choose(openrouter, info):
    assert options(await info("video", "bytedance/seedance-2.5"))["duration"]["values"][0] == 4


async def test_another_modality_than_the_one_chosen_is_told(openrouter, info):
    for asked in ("chat", "image", "embedding"):
        told = await info(asked, FLUX_VIDEO)
        assert (told["found"], told["actual_modality"], told["allowed_types"]) == (True, "video", ["video"])


async def test_a_chat_model_has_its_token_prices(openrouter, info):
    told = await info("chat", "openai/gpt-4o")
    assert (told["found"], told["actual_modality"]) == (True, "chat")
    assert (told["input_cost_per_million_tokens"], told["output_cost_per_million_tokens"]) == (2.5, 10.0)
    assert told["allowed_types"] == ["read_only", "reasoning", "vision", "code", "action"] and told["options"] == []


async def test_a_name_that_is_nearly_right(openrouter, info):
    told = await info("image", "black-forest-labs/flux-3.1-image")
    assert (told["found"], told["actual_modality"], told["suggested_model"]) == (False, None, FLUX)
    assert told["allowed_types"] == ["image_generation", *CHAT_TYPES], "nobody knows yet what it can do"


async def test_without_the_lists_nothing_is_known(openrouter, info):
    openrouter.lists_down = True
    for modality in ("image", "video", "chat"):
        told = await info(modality, FLUX)
        assert (told["found"], told["has_list"]) == (None, True), "it could not be read now"


async def test_a_vendor_without_a_list(openrouter, info):
    told = await info("image", "gpt-image-1", vendor="openai")
    assert (told["found"], told["allowed_types"], told["options"], told["prices"]) == (None, ["image_generation"], [], [])
    assert told["has_list"] is False
    assert openrouter.listed == []


ODD = [None, 3, "x", [], {"type": "enum"}, {"type": "enum", "values": "1K"}, {"type": "range", "min": 1, "max": 9},
       {"type": "enum", "values": [None, {}, "a b", "<b>", "x" * 99, True, 4]}]


@pytest.mark.parametrize("odd", ODD)
async def test_what_the_provider_sends_is_not_trusted(openrouter, info, odd):
    models = copy.deepcopy(openrouter.lists["images/models"])
    models["data"][0] |= {"supported_parameters": {"resolution": odd}, "architecture": odd}
    models["data"].append({"id": "maker/bare"})
    openrouter.lists["images/models"] = models
    openrouter.lists[f"images/models/{FLUX}/endpoints"] = {"endpoints": [odd, {"pricing": [odd]}]}
    told = await info("image", FLUX)
    assert (told["found"], told["options"], told["prices"]) == (True, [], [])
    assert (await info("image", "maker/bare"))["found"] is True


@pytest.mark.parametrize("skus", [None, [], {"cents_per_second_output": None}, {"cents_per_second_output": "inf"},
                                  {"cents_per_second_output": "-1"}, {"cents_per_second_output_9000p": "1"}])
async def test_nor_are_its_prices(openrouter, info, skus):
    models = copy.deepcopy(openrouter.lists["videos/models"])
    models["data"][0] |= {"pricing_skus": skus, "supported_durations": {"a": 1}, "supported_resolutions": [7, None]}
    openrouter.lists["videos/models"] = models
    told = await info("video", FLUX_VIDEO)
    assert told["prices"] == [] and not {"duration", "resolution"} & options(told).keys()


async def test_many_values_are_cut(openrouter, info):
    models = copy.deepcopy(openrouter.lists["images/models"])
    models["data"][0]["supported_parameters"] = {"resolution": {"type": "enum", "values": [f"{i}K" for i in range(1, 9999)]}}
    openrouter.lists["images/models"] = models
    assert len(options(await info("image", FLUX))["resolution"]["values"]) == 50


async def test_only_a_builder_asks(client, as_role, openrouter):
    as_role("Viewer")
    params = {"vendor_name": "openrouter", "modality": "image", "model_name": FLUX}
    assert (await client.get("/llm/vendors/model-info", params=params)).status_code == 403


async def test_an_unknown_modality_is_refused(client, openrouter):
    params = {"vendor_name": "openrouter", "modality": "smell", "model_name": FLUX}
    assert (await client.get("/llm/vendors/model-info", params=params)).status_code == 422
