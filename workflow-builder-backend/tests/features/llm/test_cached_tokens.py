"""Input tokens from the cache of a provider: how many they were, what they cost, and where the dashboard shows them."""

import litellm
import pytest
from langchain_core.messages import AIMessage

from app.features.llm_vendor import pricing_manager
from app.features.observability import activity_manager
from app.features.workflow.llm_provider import init_chat_llm_from_db
from tests.features.llm.litellm_kit import answers, says
from tests.features.llm.test_openrouter_prices import model, openrouter  # noqa: F401

DEEPSEEK = "~deepseek/deepseek-flash-latest"
MILLION = 1_000_000


@pytest.fixture(autouse=True)
def catalog(monkeypatch):
    pricing_manager._litellm_rates.cache_clear()
    monkeypatch.setattr(litellm, "model_cost", {
        "claude": {
            "litellm_provider": "anthropic", "input_cost_per_token": 3e-6, "output_cost_per_token": 15e-6,
            "cache_read_input_token_cost": 3e-7,
        },
        "no-cache": {"litellm_provider": "anthropic", "input_cost_per_token": 3e-6, "output_cost_per_token": 15e-6},
    })
    yield
    pricing_manager._litellm_rates.cache_clear()


@pytest.fixture
def save(fake_db):
    def row(vendor, name, given, output, cached=None):
        fake_db.seed("llm_vendors", {
            "vendor_name": vendor, "model_name": name, "input_cost_per_million_tokens": given,
            "output_cost_per_million_tokens": output, "cached_input_cost_per_million_tokens": cached,
        })

    return row


async def prompt_cost(vendor, name, cached, prompt=MILLION):
    found = await pricing_manager.calculate_usage_cost(
        vendor_name=vendor, model_name=name, prompt_tokens=prompt, cached_prompt_tokens=cached,
    )
    return found["prompt_tokens_cost"]


# -- how many -------------------------------------------------------------------------


@pytest.mark.parametrize("reply,expected", [
    ({"usage_metadata": {"input_tokens": 100, "output_tokens": 1, "total_tokens": 101, "input_token_details": {"cache_read": 60}}}, 60),
    ({"usage_metadata": {"input_tokens": 100, "output_tokens": 1, "total_tokens": 101, "input_token_details": {"cache_read": 900}}}, 100),
    ({"usage_metadata": {"input_tokens": 100, "output_tokens": 1, "total_tokens": 101, "input_token_details": {"cache_read": -5}}}, 0),
    ({"usage_metadata": {"input_tokens": 100, "output_tokens": 1, "total_tokens": 101}}, 0),
    ({"response_metadata": {"token_usage": {"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 70}}}}, 70),
    ({"response_metadata": {"token_usage": {"prompt_tokens": 100, "prompt_tokens_details": None}}}, 0),
    ({"response_metadata": {"token_usage": litellm.Usage(
        prompt_tokens=100, completion_tokens=1, total_tokens=101, prompt_tokens_details={"cached_tokens": 40},
    )}}, 40),
])
async def test_the_cached_tokens_are_a_part_of_the_input(fake_db, reply, expected):
    usage = await activity_manager.extract_usage_details(AIMessage("", **reply), "openai", "gpt-4o")
    assert (usage["prompt_tokens"], usage["cached_prompt_tokens"]) == (100, expected)
    assert usage["total_tokens"] in (100, 101)


@pytest.mark.parametrize("stream", [False, True])
async def test_a_real_call_has_its_cached_tokens_and_price_in_the_log(fake_db, save, monkeypatch, stream):
    save("openrouter", DEEPSEEK, 0.034, 0.46, 0.009)
    answers(monkeypatch, says(
        "Hello", prompt_tokens=MILLION, completion_tokens=MILLION, total_tokens=2 * MILLION,
        prompt_tokens_details={"cached_tokens": 800_000},
    ))
    llm = init_chat_llm_from_db({"vendor_name": "openrouter", "name": DEEPSEEK, "api_key": "sk-x"})
    if stream:
        _ = [chunk async for chunk in llm.astream("Hi")]
    else:
        await llm.ainvoke("Hi")
    [row] = fake_db.rows("logger_activity")
    assert (row["prompt_tokens"], row["cached_prompt_tokens"], row["total_tokens"]) == (MILLION, 800_000, 2 * MILLION)
    # 200,000 at 0.034 and 800,000 at 0.009
    assert (row["prompt_tokens_cost"], row["completion_tokens_cost"], row["total_cost"]) == (0.014, 0.46, 0.474)


# -- the price ------------------------------------------------------------------------


@pytest.mark.parametrize("cached_price,expected", [(0.5, 1.25), (0, 1.0), (None, 2.0)])
async def test_a_saved_price_of_0_is_free_and_none_is_that_of_the_input(save, cached_price, expected):
    save("openai", "own", 2, 8, cached_price)
    assert await prompt_cost("openai", "own", 500_000) == expected


async def test_a_saved_row_without_a_cached_price_gets_that_of_its_vendor(save):
    save("anthropic", "claude", 2, 8)
    assert await prompt_cost("anthropic", "claude", 500_000) == 1.15  # its own 2, not the 3 of the catalog


async def test_a_price_of_a_list_never_makes_the_cache_dearer_than_the_input(save):
    save("anthropic", "claude", 0.1, 8)
    assert await prompt_cost("anthropic", "claude", MILLION) == 0.1


async def test_a_model_that_is_not_saved_has_the_cached_price_of_the_catalog(fake_db):
    assert await prompt_cost("anthropic", "claude", MILLION) == 0.3
    assert await prompt_cost("anthropic", "no-cache", MILLION) == 3.0


async def test_a_run_never_asks_for_the_list_of_openrouter(save, openrouter):  # noqa: F811
    """OpenRouter says with each reply what it has charged. Without that, the cache costs as much as the input."""
    openrouter.models = [model(DEEPSEEK, input_cache_read="0.000000009")]
    save("openrouter", DEEPSEEK, 0.034, 0.46)
    assert await prompt_cost("openrouter", DEEPSEEK, MILLION) == 0.034
    assert openrouter.asked == 0


# -- the API --------------------------------------------------------------------------


async def test_the_form_is_told_the_cached_price(client, openrouter):  # noqa: F811
    openrouter.models = [model(DEEPSEEK, "0.000000034", "0.00000046", input_cache_read="0.000000009"), model("maker/none")]
    for vendor, name, expected in (
        ("openrouter", DEEPSEEK, 0.009), ("openrouter", "maker/none", None), ("anthropic", "claude", 0.3),
        ("anthropic", "no-cache", None), ("anthropic", "not-there", None),
    ):
        r = await client.get("/llm/vendors/price", params={"vendor_name": vendor, "model_name": name})
        assert r.json()["cached_input_cost_per_million_tokens"] == expected, name


async def test_the_cached_price_is_saved_changed_and_cleared(client, fake_db):
    prices = {"input_cost_per_million_tokens": 1, "output_cost_per_million_tokens": 2}
    made = (await client.post("/llm/vendors", json={
        "vendor_name": "openai", "model_name": "m", **prices, "cached_input_cost_per_million_tokens": 0,
    })).json()
    assert made["cached_input_cost_per_million_tokens"] == 0
    without = (await client.post("/llm/vendors", json={"vendor_name": "openai", "model_name": "n", **prices})).json()
    assert without["cached_input_cost_per_million_tokens"] is None

    async def put(**body):
        r = await client.put(f"/llm/vendors/{made['id']}", json=body)
        return r.status_code, r.json().get("cached_input_cost_per_million_tokens")

    assert await put(cached_input_cost_per_million_tokens=0.5) == (200, 0.5)
    assert await put(input_cost_per_million_tokens=3) == (200, 0.5)
    assert await put(input_cost_per_million_tokens=None) == (200, 0.5)
    assert (await put(cached_input_cost_per_million_tokens=-1))[0] == 422
    assert await put(cached_input_cost_per_million_tokens=None) == (200, None)
    assert fake_db.rows("llm_vendors")[0]["input_cost_per_million_tokens"] == 3


async def test_the_dashboard_shows_them_and_does_not_add_them(fake_db):
    for cached in (30, 50):
        await activity_manager.log_event(
            thread_id="t", event_type="llm_response", prompt_tokens=100, completion_tokens=10, total_tokens=110,
            cached_prompt_tokens=cached,
        )
    fake_db.seed("logger_activity", {"thread_id": "old", "event_type": "llm_response", "prompt_tokens": 7, "total_tokens": 7})
    summary = await activity_manager.get_usage_summary()
    [point] = (await activity_manager.get_token_usage_over_time()).data
    assert (summary.prompt_tokens, summary.cached_prompt_tokens, summary.total_tokens) == (207, 80, 227)
    assert (point.prompt_tokens, point.cached_prompt_tokens, point.total_tokens) == (207, 80, 227)


async def test_every_list_shows_them_beside_the_input_and_does_not_add_them(fake_db):
    """Also when a row is from before they were recorded, and one whose value is empty."""
    row = {
        "thread_id": "t", "event_type": "llm_response", "source": "node", "node_name": "Writer", "workflow_id": "w",
        "workflow_name": "Mails", "model_name": "m", "completion_tokens": 10,
    }
    for prompt, cached in ((100, {"cached_prompt_tokens": 80}), (50, {"cached_prompt_tokens": None}), (7, {})):
        fake_db.seed("logger_activity", {**row, "prompt_tokens": prompt, "total_tokens": prompt + 10, **cached})
    fake_db.seed("logger_activity", {
        **row, "source": "evaluation", "workflow_id": None, "workflow_name": "", "prompt_tokens": 40,
        "cached_prompt_tokens": 30, "total_tokens": 50,
    })
    manager = activity_manager
    [agent], [workflow] = (await manager.list_agents()).data, (await manager.list_workflows()).data
    [by_agent], [by_model] = (await manager.get_usage_by_agent()).data, (await manager.get_usage_by_model()).data
    for shown in (agent, workflow, by_agent):
        assert (shown.prompt_tokens, shown.cached_prompt_tokens, shown.total_tokens) == (157, 80, 187)
    assert (by_model.prompt_tokens, by_model.cached_prompt_tokens, by_model.total_tokens) == (197, 110, 237)
    detail = await manager.get_workflow_detail("w")
    assert (detail.prompt_tokens, detail.cached_prompt_tokens) == (157, 80)
    detail = await manager.get_agent_detail("Writer")  # with what the judge of this agent used
    assert (detail.prompt_tokens, detail.cached_prompt_tokens) == (197, 110)
