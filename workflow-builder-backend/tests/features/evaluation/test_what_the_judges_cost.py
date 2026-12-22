"""What a judge used is recorded with the price and the name of the system model that answered."""

import uuid

import litellm
import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_google_genai import ChatGoogleGenerativeAI

from app.dal import llm_dal
from app.features.evaluation import llm_judge, task_judge
from app.features.llm_vendor import pricing_manager

ANSWER = '{"satisfied": false, "reason": "no", "overall_score": 0.4, "dimensions": []}'
MILLION = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000, "total_tokens": 2_000_000}


async def ask_task_judge() -> None:
    result = await task_judge.validate_agent_task(
        task_instruction="Write", agent_output="Text", tools_available=[], tools_used=[], original_query="q",
        node_name="writer", thread_id="t-1", workflow_id="wf-1", workflow_name="Mailer",
    )
    assert (result.satisfied, result.reason, result.checked) == (False, "no", True)


async def ask_llm_judge() -> None:
    result = await llm_judge.evaluate_trace(None, "t-1", "wf-1", ["writer"], workflow_name="Mailer")
    assert (result.overall_score, result.status) == (0.4, "completed")


JUDGES = {
    "task": (ask_task_judge, ("task_judge", "writer", "task_validation")),
    "trust": (ask_llm_judge, ("llm_judge", "llm_judge", "evaluation")),
}


@pytest.fixture(params=JUDGES)
def judge(request, fake_db):
    """Asks one of the two judges. Returns the one event that it recorded."""
    ask, who = JUDGES[request.param]

    async def run() -> dict:
        await ask()
        [event] = fake_db.rows("logger_activity")
        assert (event["actor_name"], event["node_name"], event["node_type"]) == who
        assert (event["workflow_id"], event["workflow_name"], event["thread_id"]) == ("wf-1", "Mailer", "t-1")
        assert (event["source"], event["event_type"]) == ("evaluation", "llm_response")
        assert "sk-" not in repr(event)
        return event

    return run


@pytest.fixture(autouse=True)
def prices(monkeypatch):
    pricing_manager._litellm_rates.cache_clear()
    monkeypatch.setattr(litellm, "model_cost", {
        "gpt-4o": {"litellm_provider": "openai", "input_cost_per_token": 2.5e-06, "output_cost_per_token": 1e-05},
    })


@pytest.fixture
def system_models(fake_db, monkeypatch):
    """Store the system models, the first one as primary. Those named in ``down`` do not answer."""
    down: list[str] = []

    async def complete(**kwargs):
        if kwargs["model"] in down:
            raise ConnectionError("refused")
        return {"choices": [{"message": {"role": "assistant", "content": ANSWER}}], "usage": MILLION}

    async def gemini(self, *args, **kwargs):
        message = AIMessage(
            content=ANSWER, response_metadata={"model_name": "gemini-2.5-flash"},
            usage_metadata={"input_tokens": 1_000_000, "output_tokens": 1_000_000, "total_tokens": 2_000_000},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr("litellm.acompletion", complete)
    monkeypatch.setattr(ChatGoogleGenerativeAI, "_agenerate", gemini)

    def store(*models: tuple[str, str]) -> None:
        ids = [str(uuid.uuid4()) for _ in models]
        for config_id, (vendor, name) in zip(ids, models, strict=True):
            fake_db.seed("llm_configs", {
                "id": config_id, "vendor_name": vendor, "name": name, "type": "read_only", "status": "production",
                "api_key": llm_dal.encrypt_value("sk-dummy"), "base_url": None, "max_tokens": 16384, "temperature": 0.0,
            })
        fake_db.seed("system_settings", dict(
            zip(("primary_llm_config_id", "secondary_llm_config_id"), ids, strict=False), id="s"))

    store.down = down
    return store


def save_price(fake_db, vendor: str, name: str, cost: float = 7) -> None:
    fake_db.seed("llm_vendors", {
        "id": str(uuid.uuid4()), "vendor_name": vendor, "model_name": name,
        "input_cost_per_million_tokens": cost, "output_cost_per_million_tokens": cost + 2,
    })


def costs(event: dict) -> tuple:
    return event["prompt_tokens_cost"], event["completion_tokens_cost"], event["total_cost"]


@pytest.mark.parametrize("vendor,name,recorded", [
    ("openai", "gpt-4o", "gpt-4o"), ("openai", "openai/gpt-4o", "gpt-4o"),
    ("openrouter", "openai/gpt-4o", "gpt-4o"),
    ("openrouter", "anthropic/claude-sonnet-5.5", "claude-sonnet-5.5"),
    ("vertex_ai", "gemini-2.5-flash", "gemini-2.5-flash"),  # its answers name the model without the vendor
])
async def test_a_judge_costs_what_was_saved(judge, system_models, fake_db, vendor, name, recorded):
    system_models((vendor, name))
    save_price(fake_db, vendor, name)
    event = await judge()
    assert costs(event) == (7.0, 9.0, 16.0)
    assert event["model_name"] == recorded
    assert {k: event[k] for k in MILLION} == MILLION


async def test_the_model_that_answered_is_the_one_that_is_paid(judge, system_models, fake_db):
    system_models(("openai", "gpt-4o"), ("openrouter", "anthropic/claude-sonnet-5.5"))
    system_models.down.append("openai/gpt-4o")
    save_price(fake_db, "openai", "gpt-4o", 1)
    save_price(fake_db, "openrouter", "anthropic/claude-sonnet-5.5", 7)
    event = await judge()
    assert (event["model_name"], costs(event)) == ("claude-sonnet-5.5", (7.0, 9.0, 16.0))


async def test_without_a_saved_price_that_of_litellm_is_used(judge, system_models):
    system_models(("openai", "gpt-4o"))
    assert costs(await judge()) == (2.5, 10.0, 12.5)


async def broken_tokens(self, *args, **kwargs):
    message = AIMessage(content=ANSWER, response_metadata={"token_usage": {"prompt_tokens": "many"}})
    return ChatResult(generations=[ChatGeneration(message=message)])


async def no_database(**kwargs):
    raise RuntimeError("sk-secret")


@pytest.mark.parametrize("ask", [ask_task_judge, ask_llm_judge])
async def test_usage_that_cannot_be_recorded_does_not_change_the_verdict(
    system_models, fake_db, monkeypatch, caplog, ask,
):
    system_models(("vertex_ai", "gemini-2.5-flash"))
    monkeypatch.setattr(ChatGoogleGenerativeAI, "_agenerate", broken_tokens)
    await ask()
    assert fake_db.rows("logger_activity") == []
    [failure] = [r.getMessage() for r in caplog.records if "Failed to log the usage" in r.getMessage()]
    assert failure.endswith("t-1: ValueError") and "sk-" not in caplog.text


@pytest.mark.parametrize("ask", [ask_task_judge, ask_llm_judge])
async def test_the_tokens_count_when_the_price_cannot_be_found_out(system_models, fake_db, monkeypatch, caplog, ask):
    system_models(("vertex_ai", "gemini-2.5-flash"))
    monkeypatch.setattr(pricing_manager, "calculate_usage_cost", no_database)
    await ask()
    [event] = fake_db.rows("logger_activity")
    assert ({k: event[k] for k in MILLION}, costs(event)) == (MILLION, (0, 0, 0))
    assert "RuntimeError" in caplog.text and "sk-" not in caplog.text
