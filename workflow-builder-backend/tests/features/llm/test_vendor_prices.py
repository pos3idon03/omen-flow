"""What the form of the LLM vendors is told about the price of a model, and which providers it may save."""

import re
from pathlib import Path

import litellm
import pytest

from app.features.llm_vendor import pricing_manager

PROVIDERS = Path(__file__).resolve().parents[4] / "workflow-builder-frontend/src/types/litellmProviders.ts"
UNKNOWN = (None, None)


def entry(provider: str, *prices: float) -> dict:
    return {"litellm_provider": provider, **dict(zip(("input_cost_per_token", "output_cost_per_token"), prices))}


@pytest.fixture(autouse=True)
def catalog(monkeypatch):
    """Entries like those of LiteLLM 1.113.3. The catalog itself is renewed from the internet while the app runs."""
    pricing_manager._litellm_rates.cache_clear()
    monkeypatch.setattr(litellm, "model_cost", {
        "gpt-4o": entry("openai", 2.5e-06, 1e-05),
        "gpt-3.5-turbo-instruct": entry("text-completion-openai", 1.5e-06, 2e-06),
        "gemini/gemini-2.5-flash": entry("gemini", 3e-07, 2.5e-06),
        "gemini-2.5-flash": entry("vertex_ai-language-models", 3e-07, 2.5e-06),
        "vertex_ai/claude-sonnet-4-5": entry("vertex_ai-anthropic_models", 3e-06, 1.5e-05),
        "anthropic.claude-sonnet-4-5-20250929-v1:0": entry("bedrock_converse", 3e-06, 1.5e-05),
        "amazon.nova-pro-v1:0": entry("bedrock_converse", 8e-07, 3.2e-06),
        "bedrock_mantle/openai.gpt-oss-20b": entry("bedrock_mantle", 7.5e-08, 3e-07),
        "azure/gpt-4o": entry("azure", 2.5e-06, 1e-05),
        "command-a-03-2025": entry("cohere_chat", 2.5e-06, 1e-05),
        "jamba-1.5-large": entry("ai21", 2e-06, 8e-06),
        "ollama/llama2": entry("ollama", 0.0, 0.0),
        "together_ai/thinkingmachines/Inkling": entry("together_ai", 1e-06, 4.05e-06),
        "codestral/codestral-latest": entry("codestral", 0.0, 0.0),
        "codestral-latest": entry("openai", 1e-06, 3e-06),  # invented: the same name at a vendor that is paid
        "gemini/gemini-exp-1206": entry("gemini", 0, 0),
        "gemini-exp-1206": entry("gemini", 3e-07, 2.5e-06),
        "gemini/lyria-3-pro-preview": entry("gemini", 0, 0) | {"output_cost_per_image": 0.08},
        "azure/standard/1024-x-1024/dall-e-3": entry("azure") | {"output_cost_per_token": 0.0, "input_cost_per_pixel": 3.8e-08},
        "dashscope/qwen-plus-latest": entry("dashscope") | {"tiered_pricing": []},
        "twelvelabs.pegasus-1-2-v1:0": entry("bedrock_converse") | {"output_cost_per_token": 7.5e-06},
    })


@pytest.fixture
def price(client):
    async def ask(vendor: str, model: str) -> tuple:
        r = await client.get("/llm/vendors/price", params={"vendor_name": vendor, "model_name": model})
        assert r.status_code == 200, r.text
        assert set(r.json()) == {
            "input_cost_per_million_tokens", "output_cost_per_million_tokens", "cached_input_cost_per_million_tokens",
            "suggested_model",
        }
        return r.json()["input_cost_per_million_tokens"], r.json()["output_cost_per_million_tokens"]

    return ask


async def test_a_known_price_is_given_per_million_tokens(price):
    assert await price("openai", "gpt-4o") == (2.5, 10.0)


async def test_a_price_has_no_noise_of_floats(price):
    assert await price("bedrock", "amazon.nova-pro-v1:0") == (0.8, 3.2)  # 8e-07 * 1_000_000 is 0.7999999999999999


async def test_a_model_whose_name_has_capitals_in_the_catalog_is_found(price):
    assert await price("together_ai", "thinkingmachines/Inkling") == (1.0, 4.05)


@pytest.mark.parametrize("vendor,model", [(" OpenAI ", " GPT-4o "), ("opanai", "gpt-4o")])
async def test_names_are_read_as_when_they_are_saved(price, vendor, model):
    assert await price(vendor, model) == (2.5, 10.0)


@pytest.mark.parametrize("vendor,model,expected", [
    ("vertex_ai", "gemini-2.5-flash", (0.3, 2.5)),
    ("vertex_ai", "claude-sonnet-4-5", (3.0, 15.0)),
    ("bedrock", "anthropic.claude-sonnet-4-5-20250929-v1:0", (3.0, 15.0)),
    ("cohere_chat", "command-a-03-2025", (2.5, 10.0)),
    ("cohere", "command-a-03-2025", (2.5, 10.0)),
    ("ai21_chat", "jamba-1.5-large", (2.0, 8.0)),
    ("openai", "gpt-3.5-turbo-instruct", (1.5, 2.0)),
])
async def test_a_vendor_is_found_by_the_other_names_it_has_in_the_catalog(price, vendor, model, expected):
    assert await price(vendor, model) == expected


@pytest.mark.parametrize("vendor,model", [
    ("openrouter", "gpt-4o"), ("azure_ai", "gpt-4o"), ("azure_ai", "azure/gpt-4o"), ("litellm_proxy", "gpt-4o"),
    ("anthropic", "anthropic.claude-sonnet-4-5-20250929-v1:0"), ("bedrock", "bedrock_mantle/openai.gpt-oss-20b"),
])
async def test_the_price_of_another_vendor_is_not_given(price, vendor, model):
    assert await price(vendor, model) == UNKNOWN


@pytest.mark.parametrize("vendor,model", [("openai", "no-such-model"), ("dashscope", "qwen-plus-latest")])
async def test_a_model_without_a_price_is_unknown_and_not_free(price, vendor, model):
    assert await price(vendor, model) == UNKNOWN


@pytest.mark.parametrize("vendor", ["ollama", "ollama_chat"])
async def test_a_free_model_costs_zero(price, vendor):
    assert await price(vendor, "llama2") == (0.0, 0.0)


@pytest.mark.parametrize("vendor,model", [("gemini", "lyria-3-pro-preview"), ("azure", "standard/1024-x-1024/dall-e-3")])
async def test_a_model_that_is_paid_in_another_way_is_unknown_and_not_free(price, vendor, model):
    assert await price(vendor, model) == UNKNOWN


async def test_a_model_that_the_vendor_has_free_and_priced_is_not_free(price, cost):
    assert await price("gemini", "gemini-exp-1206") == await cost("gemini", "gemini-exp-1206") == (0.3, 2.5)


async def test_only_the_price_that_is_known_is_given(price):
    assert await price("bedrock", "twelvelabs.pegasus-1-2-v1:0") == (None, 7.5)


@pytest.mark.parametrize("params", [
    {}, {"vendor_name": "openai"}, {"model_name": "gpt-4o"}, {"vendor_name": "", "model_name": "gpt-4o"},
    {"vendor_name": "openai", "model_name": "  "}, {"vendor_name": "no-such-vendor", "model_name": "gpt-4o"},
])
async def test_a_price_needs_a_vendor_and_a_model(client, params):
    assert (await client.get("/llm/vendors/price", params=params)).status_code in (400, 422)


async def test_only_a_builder_asks_for_a_price(client, as_role):
    params = {"vendor_name": "openai", "model_name": "gpt-4o"}
    as_role("Viewer")
    assert (await client.get("/llm/vendors/price", params=params)).status_code == 403
    as_role("Builder")
    assert (await client.get("/llm/vendors/price", params=params)).status_code == 200


# -- what a run has cost ----------------------------------------------------------------


@pytest.fixture
def cost(fake_db):
    """The cost of a million tokens each way."""
    async def ask(vendor: str, model: str) -> tuple:
        found = await pricing_manager.calculate_usage_cost(
            vendor_name=vendor, model_name=model, prompt_tokens=1_000_000, completion_tokens=1_000_000,
        )
        return found["prompt_tokens_cost"], found["completion_tokens_cost"]

    return ask


@pytest.mark.parametrize("vendor,model,expected", [
    ("ai21", "jamba-1.5-large", (2.0, 8.0)), ("ai21_chat", "jamba-1.5-large", (2.0, 8.0)),
    ("together_ai", "thinkingmachines/inkling", (1.0, 4.05)),
])
async def test_a_run_costs_what_the_form_says(price, cost, vendor, model, expected):
    assert await cost(vendor, model) == await price(vendor, model) == expected


@pytest.mark.parametrize("vendor,model", [("azure_ai", "gpt-4o"), ("openrouter", "gpt-4o"), ("no-such-vendor", "gpt-4o")])
async def test_a_run_without_a_price_of_its_vendor_is_estimated(cost, vendor, model):
    assert await cost(vendor, model) == (2.5, 10.0)


async def test_a_run_of_a_free_model_is_not_estimated(cost):
    assert await cost("codestral", "codestral-latest") == (0.0, 0.0)


@pytest.mark.parametrize("vendor,model", [("", "gpt-4o"), ("openai", ""), (" ", " "), ("no-such-vendor", "no-such-model")])
async def test_a_run_of_anything_is_recorded(cost, vendor, model):
    assert await cost(vendor, model) == (0.0, 0.0)


async def test_a_saved_price_wins(cost, fake_db):
    fake_db.seed("llm_vendors", {
        "id": "v1", "vendor_name": "openai", "model_name": "gpt-4o",
        "input_cost_per_million_tokens": 7, "output_cost_per_million_tokens": 9,
    })
    assert await cost("openai", "gpt-4o") == (7.0, 9.0)


# -- the providers of the form ------------------------------------------------------------


@pytest.mark.skipif(not PROVIDERS.exists(), reason="only the backend is here")
async def test_every_provider_of_the_form_is_saved(client, fake_db):
    offered = re.findall(r"value: '(\w+)'", PROVIDERS.read_text())
    assert len(offered) > 30
    prices = {"input_cost_per_million_tokens": 1, "output_cost_per_million_tokens": 2}
    refused = [
        name for name in offered
        if (await client.post("/llm/vendors", json={"vendor_name": name, "model_name": "m", **prices})).status_code != 201
    ]
    assert refused == []
    assert [row["vendor_name"] for row in fake_db.rows("llm_vendors")] == offered
