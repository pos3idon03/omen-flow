"""The prices of OpenRouter's own list, and the name that the form suggests when it knows no price."""

import asyncio
import gzip
import json
import logging

import httpx
import litellm
import pytest

from app.features.llm_vendor import openrouter_prices, pricing_manager
from app.features.workflow.llm_provider import _extract_model_string

UNKNOWN = (None, None, None)


def model(name: str, prompt="0.000002", completion="0.00001", output=("text",), **prices) -> dict:
    return {
        "id": name, "architecture": {"output_modalities": list(output)},
        "pricing": {"prompt": prompt, "completion": completion, **prices},
    }


MODELS = [
    model("openai/gpt-4o", "0.0000025", "0.00001", web_search="0.01",
          overrides=[{"min_prompt_tokens": 272000, "prompt": "0.000016"}]),
    model("openai/gpt-4o:batch", "0.00000125", "0.000005"),
    model("anthropic/claude-sonnet-5.5"), model("anthropic/claude-sonnet-5.5:batch"),
    model("~anthropic/claude-sonnet-latest", "0.000003"),
    model("Maker/Tiny", "0.000000026", "0.00000004"),
    model("a/same-name"), model("b/same-name"),
    model("meta/muse:free", "0", "0"),
    model("maker/free-but-search", "0", "0", web_search="0.01"),
    model("maker/paid-per-request", "0", "0", request="0.02"),
    model("maker/paid-per-image", "0", "0", image="0.02"),
    model("maker/songs", "0", "0", output=("text", "audio")),
    model("openrouter/auto", "-1", "-1"), model("openrouter/free", "0", "0"),
    model("maker/half", "0.000001", "-1"),
    model("maker/words", "a lot", ""), model("maker/nothing", None, None), model("maker/endless", "inf", "nan"),
    model("maker/huge", "1e308", "1e308"), model("maker/huge-number", 10**400, "0.000001"),
    model("maker/" + "x" * 300), model("maker/näme"), model("maker/<b>bold"), model("maker/two words"), model(""),
    {"id": "maker/no-pricing"}, {"id": "maker/odd", "pricing": [], "architecture": "x"}, {"id": None}, "x", None,
]


class OpenRouter:
    """Answers with ``models``, or with ``trouble``: an error, or a status, a body and headers. Counts the requests."""

    def __init__(self) -> None:
        self.models, self.trouble, self.asked, self.now = MODELS, None, 0, 1000.0

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.asked += 1
        assert str(request.url) == "https://openrouter.ai/api/v1/models" and "authorization" not in request.headers
        assert request.headers["accept-encoding"] == "identity"
        await asyncio.sleep(0)
        if isinstance(self.trouble, Exception):
            raise self.trouble
        status, body, *headers = self.trouble or (200, listed(self.models))
        return httpx.Response(status, stream=httpx.ByteStream(body), headers=dict(headers))


def listed(models: list) -> bytes:
    return json.dumps({"data": models}).encode()


@pytest.fixture
def openrouter(monkeypatch, no_openrouter) -> OpenRouter:
    fake = OpenRouter()
    monkeypatch.setattr(
        openrouter_prices, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake.handle)),
    )
    monkeypatch.setattr(openrouter_prices, "_now", lambda: fake.now)
    return fake


@pytest.fixture(autouse=True)
def catalog(monkeypatch):
    def entry(provider, cost=3e-06):
        return {"litellm_provider": provider, "input_cost_per_token": cost, "output_cost_per_token": cost}

    pricing_manager._litellm_rates.cache_clear()
    monkeypatch.setattr(litellm, "model_cost", {
        "openrouter/openai/gpt-4o": entry("openrouter", 9e-06), "openrouter/old/retired-1": entry("openrouter"),
        "openrouter/openrouter/auto": entry("openrouter", 0.0),
        "claude-sonnet-5-5": entry("anthropic"), "claude-opus-5-5": entry("anthropic"),
        "claude-haiku-4-5": entry("anthropic"), "claude-unpriced-1": {"litellm_provider": "anthropic"},
        "gpt-4o": entry("openai"), "gpt-4o-mini": entry("openai"), "gemini-2.5-flash": entry("vertex_ai-language-models"),
        "vertex_ai/claude-sonnet-4-5": entry("vertex_ai-anthropic_models"),
        "together_ai/thinkingmachines/Inkling": entry("together_ai"), "azure/gpt-5": entry("azure"),
        "perplexity/sonar": entry("perplexity", 1e-06), "perplexity/perplexity/sonar": entry("perplexity", 2.5e-07),
        "perplexity/perplexity/kimi-3": entry("perplexity"),
        "groq/llama-sonic": entry("groq"), "groq/llama-sonik": entry("groq"),
        "mistral/devstral-latest": entry("mistral"), "mistral/mistral-small-latest": entry("mistral"),
    })


@pytest.fixture
def ask(client):
    async def get(vendor: str, name: str) -> tuple:
        r = await client.get("/llm/vendors/price", params={"vendor_name": vendor, "model_name": name})
        assert r.status_code == 200, r.text
        return tuple(r.json()[k] for k in (
            "input_cost_per_million_tokens", "output_cost_per_million_tokens", "suggested_model",
        ))

    return get


# -- the price ------------------------------------------------------------------------


@pytest.mark.parametrize("name,expected", [
    ("openai/gpt-4o", (2.5, 10.0)), (" OpenAI/GPT-4o ", (2.5, 10.0)), ("openai/gpt-4o:batch", (1.25, 5.0)),
    ("~anthropic/claude-sonnet-latest", (3.0, 10.0)), ("maker/tiny", (0.026, 0.04)),
    ("meta/muse:free", (0.0, 0.0)), ("maker/free-but-search", (0.0, 0.0)), ("maker/half", (1.0, None)), ("maker/huge-number", (None, 1.0)),
    ("openrouter/openai/gpt-4o", (2.5, 10.0)),  # the app sends it without the vendor
   
    ("old/retired-1", (3.0, 3.0)),  # only LiteLLM has it
])
async def test_a_model_of_openrouter_has_its_price(openrouter, ask, name, expected):
    assert await ask("openrouter", name) == (*expected, None)


@pytest.mark.parametrize("name", [
    "openrouter/auto", "maker/paid-per-request", "maker/paid-per-image", "maker/songs", "maker/words", "maker/nothing",
    "maker/endless", "maker/huge", "maker/no-pricing", "maker/odd", "openrouter/openrouter/auto",
])
async def test_a_price_that_is_not_clear_is_unknown_and_never_free(openrouter, ask, name):
    assert await ask("openrouter", name) == UNKNOWN


async def test_other_vendors_do_not_ask_openrouter(openrouter, ask):
    assert await ask("openai", "gpt-4o") == (3.0, 3.0, None)
    assert await ask("anthropic", "no-such-model") == UNKNOWN
    assert openrouter.asked == 0


async def test_a_run_does_not_ask_openrouter(openrouter, fake_db):
    cost = await pricing_manager.calculate_usage_cost(
        vendor_name="openrouter", model_name="anthropic/claude-sonnet-5.5", prompt_tokens=1_000_000,
    )
    assert cost["total_cost"] == 0.0 and openrouter.asked == 0


async def test_the_price_is_that_of_the_name_that_is_sent(ask):
    """``_extract_model_string`` leaves out the vendor once."""
    for typed, rate in {"sonar": 1.0, "perplexity/sonar": 1.0, "perplexity/perplexity/sonar": 0.25}.items():
        sent = _extract_model_string({"vendor_name": "perplexity", "name": typed})
        assert litellm.model_cost[sent]["input_cost_per_token"] * 1_000_000 == rate
        assert await ask("perplexity", typed) == (rate, rate, None)
    assert await ask("together_ai", "thinkingmachines/Inkling") == (3.0, 3.0, None)


async def test_a_run_costs_what_was_saved_with_the_vendor_in_front(fake_db):
    for vendor, name in (("openrouter", "openrouter/openai/gpt-4o"), ("perplexity", "perplexity/sonar")):
        fake_db.seed("llm_vendors", {
            "id": name, "vendor_name": vendor, "model_name": name,
            "input_cost_per_million_tokens": 7, "output_cost_per_million_tokens": 9,
        })
        cost = await pricing_manager.calculate_usage_cost(vendor_name=vendor, model_name=name, prompt_tokens=1_000_000)
        assert cost["total_cost"] == 7.0


async def test_names_have_a_length(client):
    for params in ({"vendor_name": "v" * 101, "model_name": "m"}, {"vendor_name": "openai", "model_name": "m" * 501}):
        assert (await client.get("/llm/vendors/price", params=params)).status_code == 422
    params = {"vendor_name": "openai", "model_name": "m" * 500}
    assert (await client.get("/llm/vendors/price", params=params)).status_code == 200


async def test_only_sane_names_are_kept(openrouter, ask):
    await ask("openrouter", "openai/gpt-4o")
    kept = set(openrouter_prices._kept["models"].content)
    assert {"maker/tiny", "~anthropic/claude-sonnet-latest", "openai/gpt-4o:batch"} <= kept
    assert not any(len(name) > 200 or set(name) & set("ä< ") or not name for name in kept)


# -- the list -------------------------------------------------------------------------


async def test_the_list_is_kept_for_an_hour(openrouter, ask):
    await ask("openrouter", "openai/gpt-4o")
    openrouter.now += 3500
    openrouter.models = [model("openai/gpt-4o", "0.000007", "0")]
    assert await ask("openrouter", "openai/gpt-4o") == (2.5, 10.0, None)
    assert openrouter.asked == 1
    openrouter.now += 200
    assert await ask("openrouter", "openai/gpt-4o") == (7.0, 0.0, None)
    assert openrouter.asked == 2


async def test_lookups_at_the_same_time_fetch_it_once(openrouter, ask):
    answers = await asyncio.gather(*(ask("openrouter", "openai/gpt-4o") for _ in range(8)))
    assert set(answers) == {(2.5, 10.0, None)} and openrouter.asked == 1


INFLATES = gzip.compress(listed(MODELS) + b" " * 50_000_000)
TROUBLE = {
    "ConnectError": httpx.ConnectError("secret text"), "ReadTimeout": httpx.ReadTimeout("secret text"),
    "status 500": (500, b"secret text"), "status 302": (302, b"", ("location", "https://elsewhere.example")),
    "not JSON": (200, b"<html>secret text"), "no models": (200, b"[]"), "no models ": (200, b'{"data": []}'),
    "no models  ": (200, b'{"data": 3}'), "no models   ": (200, listed([model("secret text")])),
    "too long": (200, b" " * (10 * 1024 * 1024 + 1)), "not JSON ": (200, b"[" * 200_000),
    "not JSON  ": (200, INFLATES, ("content-encoding", "gzip")),
}


def warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == openrouter_prices.logger.name and r.levelname == "WARNING"]


@pytest.mark.parametrize("reason", TROUBLE)
async def test_without_the_list_the_catalog_of_litellm_is_used(openrouter, ask, caplog, reason):
    openrouter.trouble = TROUBLE[reason]
    with caplog.at_level(logging.DEBUG, logger=openrouter_prices.logger.name):
        for _ in range(3):
            assert await ask("openrouter", "openai/gpt-4o") == (9.0, 9.0, None)
        assert openrouter.asked == 1, "it is not asked again at every key that is pressed"
        openrouter.now += 61
        await ask("openrouter", "openai/gpt-4o")
    assert openrouter.asked == 2
    [warning] = warnings(caplog)
    assert f"({reason.strip()})" in warning and "secret" not in caplog.text
    openrouter.trouble = None
    openrouter.now += 61
    assert await ask("openrouter", "openai/gpt-4o") == (2.5, 10.0, None)


async def test_a_long_outage_is_told_once_a_day(openrouter, ask, caplog):
    await ask("openrouter", "openai/gpt-4o")
    openrouter.trouble = (500, b"")
    for _ in range(50):
        openrouter.now += 3600
        assert await ask("openrouter", "openai/gpt-4o") == (2.5, 10.0, None)
    told = warnings(caplog)
    assert len(told) == 3 and ["1 hours" in told[0], "25 hours" in told[1], "49 hours" in told[2]] == [True] * 3


async def test_an_older_list_is_better_than_none(openrouter, ask):
    await ask("openrouter", "openai/gpt-4o")
    openrouter.trouble = httpx.ConnectError("no network")
    openrouter.now += 4000
    for _ in range(3):
        assert await ask("openrouter", "openai/gpt-4o") == (2.5, 10.0, None)
    assert openrouter.asked == 2


async def test_the_form_does_not_wait_long(openrouter, ask, monkeypatch):
    async def never(request):
        await asyncio.sleep(60)

    monkeypatch.setattr(openrouter_prices, "_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(openrouter, "handle", never)
    async with asyncio.timeout(5):
        assert await ask("openrouter", "openai/gpt-4o") == (9.0, 9.0, None)


# -- the suggestion ---------------------------------------------------------------------


@pytest.mark.parametrize("vendor,typed,name", [
    ("anthropic", "claude-sonnet-5.5", "claude-sonnet-5-5"), ("anthropic", "Claude Sonnet 5.5", "claude-sonnet-5-5"),
    ("anthropic", "claude-sonet-5-5", "claude-sonnet-5-5"), ("anthropic", "claude_haiku_4.5", "claude-haiku-4-5"),
    ("openai", "gpt4o", "gpt-4o"), ("vertex_ai", "gemini-2-5-flash", "gemini-2.5-flash"),
    ("vertex_ai", "claude-sonnet-4.5", "claude-sonnet-4-5"),
    ("perplexity", "sonnar", "sonar"), ("perplexity", "perplexity/sonnar", "sonar"),
    ("openrouter", "openrouter/openai/gpt4o", "openai/gpt-4o"),
    ("openrouter", "anthropic/claude-sonnet-5-5", "anthropic/claude-sonnet-5.5"),
    ("openrouter", "claude-sonnet-5.5", "anthropic/claude-sonnet-5.5"),
    ("openrouter", "claude-sonet-5-5", "anthropic/claude-sonnet-5.5"),
    ("openrouter", "antropic/claude-sonnet-5.5", "anthropic/claude-sonnet-5.5"),
    ("openrouter", "anthropic/claude-sonnet-latest", "~anthropic/claude-sonnet-latest"),
])
async def test_a_very_similar_name_is_suggested_without_its_price(openrouter, ask, vendor, typed, name):
    assert await ask(vendor, typed) == (None, None, name)
    assert (await ask(vendor, name))[0] is not None


@pytest.mark.parametrize("vendor,typed", [
    ("openai", "gpt-4x"), ("openai", "gpt-4.1"), ("openai", "gpt-5"), ("openai", "gpt-4o-nano"), ("openai", "no-such-model"),
    ("anthropic", "claude-sonnet-5-6"), ("anthropic", "claude-sonnet-5"), ("anthropic", "claude-sonnet-55"),
    ("anthropic", "claude-opus-4-5"), ("anthropic", "claude"), ("anthropic", "5-5"), ("anthropic", "..."),
    ("anthropic", "gpt4o"),  # another vendor has it
    ("anthropic", "claude-unpriced-1"), ("anthropic", "claude-unpriced.1"),  # the first is right, neither has a price
    ("mistral", "codestral-latest"), ("mistral", "magistral-small-latest"),  # other models, not typing errors
    ("groq", "llama-sonix"),  # two are equally near
    ("openrouter", "same-name"), ("openrouter", "anthropic/claude-sonnet-5.6"), ("openrouter", "openai/gpt-4x"),
    ("openrouter", "openai/gpt-4o:free"), ("openrouter", "openai/gpt-4o:batc"),  # a batch cannot be chatted with
    ("openrouter", "openrouter/fre"), ("openrouter", "free"),  # the app would send "free" for "openrouter/free"
    ("perplexity", "perplexity/perplexity/kimmi-3"),  # it would send "kimi-3"
    ("together_ai", "thinkingmachines/inklin"),  # a name with capitals is saved without them
])
async def test_nothing_is_suggested_when_it_could_be_wrong(openrouter, ask, vendor, typed):
    assert await ask(vendor, typed) == UNKNOWN


async def test_without_the_list_a_name_of_litellm_is_suggested(openrouter, ask):
    openrouter.trouble = httpx.ConnectError("no network")
    assert await ask("openrouter", "openai/gpt4o") == (None, None, "openai/gpt-4o")
