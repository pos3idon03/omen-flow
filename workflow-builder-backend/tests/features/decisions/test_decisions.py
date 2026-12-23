"""A decision model answers typed questions: Jev at TypeSafe or any host of its API, or any chat model in its place.

The settings name the decision models, primary first. A router of type ``decision`` asks which of its
outgoing steps comes next, and takes its fallback when the answer is not sure enough.
"""

import asyncio
import json
import uuid

import httpx2
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from typesafe_sdk import Choice

from app.dal import llm_dal
from app.dtos.settings_dto import UpdateSystemSettingsRequest
from app.features.decisions import decision_service
from app.features.decisions.decision_service import DecisionFailedError, NoDecisionModelError, decide
from app.features.settings import settings_manager
from app.features.workflow import workflow_compiler
from app.utils.errors import PIIDetectedError, WorkflowBuilderError, WorkflowCompilationError
from app.utils.model_calls import finish_lines

ROUTE = {"route": Choice(criteria={"billing": "Money matters", "support": "Anything else"})}
OPENROUTER = {"vendor_name": "openrouter", "name": "typesafe/jev-1.16"}


@pytest.fixture
def models(fake_db):
    """Save configs and make them the decision models of the settings, in the given order."""
    def save(*rows: dict, threshold: float | None = None) -> list[str]:
        ids = []
        for row in rows:
            config_id = str(uuid.uuid4())
            fake_db.seed("llm_configs", {
                "id": config_id, "type": "decision", "status": "production", "max_tokens": 100, "temperature": 0.0,
                "base_url": None, **row, "api_key": llm_dal.encrypt_value(row.get("api_key", "")),
            })
            ids.append(config_id)
        settings = {"id": str(uuid.uuid4()), "primary_decision_config_id": ids[0] if ids else None,
                    "secondary_decision_config_id": ids[1] if len(ids) > 1 else None}
        if threshold is not None:
            settings["decision_confidence_threshold"] = threshold
        fake_db.tables["system_settings"] = [settings]
        return ids

    return save


@pytest.fixture
def chat(monkeypatch):
    """What chat models were asked. They answer with ``chat.reply``, or fail when ``chat.down`` is set."""
    class Chat(list):
        down = False
        reply = {"answers": {"route": {"billing": 0.9, "support": 0.1}}}

    chat = Chat()

    async def complete(**kwargs):
        chat.append(kwargs)
        if chat.down:
            raise RuntimeError("down")
        content = json.dumps(chat.reply)
        return {"choices": [{"message": {"role": "assistant", "content": content}}], "usage": {}}

    monkeypatch.setattr("litellm.acompletion", complete)
    return chat


@pytest.fixture
def typesafe(monkeypatch):
    """The requests that reached a System One API. It answers billing, with ``typesafe.confidence``."""
    class Seen(list):
        confidence = 0.92
        answer = "choice"  # or "noul", to every question

    seen = Seen()

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        names = json.loads(request.content)["questions"]
        choice = {"type": "choice", "choice": "billing", "confidence": seen.confidence,
                  "probabilities": {"billing": seen.confidence, "support": 1 - seen.confidence}}
        given = choice if seen.answer == "choice" else {"type": "noul", "noul": 0.99}
        return httpx2.Response(200, json={
            "model": "jev-2026-09", "usage": {"input_tokens": 10, "output_tokens": 1},
            "answers": {name: given for name in names},
        })

    monkeypatch.setattr(decision_service, "_TRANSPORT", httpx2.MockTransport(answer))
    return seen


# -- where a decision is asked ------------------------------------------------------------


async def test_jev_is_asked_at_typesafe_with_its_key(models, typesafe, fake_db):
    models({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"})

    answer = (await decide("Refund my last invoice", ROUTE)).answers["route"]

    assert (answer.choice, answer.confidence) == ("billing", 0.92)
    request = typesafe[0]
    assert str(request.url) == "https://api.typesafe.ai/v1/systemone"
    assert request.headers["authorization"] == "Bearer ts-key"
    body = json.loads(request.content)
    assert body["model"] == "jev-latest" and body["state"] == "Refund my last invoice"


@pytest.mark.parametrize("model,tokens", [
    ({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"}, 11),
    ({"vendor_name": "openai", "name": "gpt-4o", "api_key": "sk-x"}, 0),
])
async def test_a_decision_is_counted_once_whoever_answers_it(models, typesafe, chat, fake_db, model, tokens):
    models(model)
    await decide("Refund", ROUTE)
    await finish_lines()
    [line] = fake_db.rows("logger_activity")
    assert (line["source"], line["event_type"], line["thread_id"]) == ("decisions", "llm_response", "no_run")
    assert (line["model_name"], line["total_tokens"]) == (model["name"], tokens) and "Refund" not in repr(line)


@pytest.mark.parametrize("model", [
    {"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"}, {"vendor_name": "openai", "name": "gpt-4o", "api_key": "sk-x"},
])
async def test_a_slow_log_does_not_cost_the_decision_its_time(models, typesafe, chat, fake_db, monkeypatch, model):
    go_on = asyncio.Event()

    async def slow(**_):
        await go_on.wait()

    monkeypatch.setattr("app.features.observability.activity_manager.log_event", slow)
    monkeypatch.setattr(decision_service, "TIMEOUT_SECONDS", 0.5)  # less than a call waits for its line
    models(model)
    assert (await decide("Refund", ROUTE)).answers["route"]
    go_on.set()
    await finish_lines()


async def test_jev_can_be_asked_wherever_its_api_is_hosted(models, typesafe, fake_db):
    models({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "az-key",
            "base_url": "https://my-foundry.example.com/typesafe"})

    await decide("Refund", ROUTE)

    assert str(typesafe[0].url) == "https://my-foundry.example.com/typesafe/v1/systemone"
    assert typesafe[0].headers["authorization"] == "Bearer az-key"


async def test_a_host_that_somebody_entered_never_gets_the_key_of_this_server(models, typesafe, fake_db, monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "key-of-this-server")
    models({"vendor_name": "typesafe", "name": "jev-latest", "base_url": "https://elsewhere.example.com"})

    await decide("Refund", ROUTE)

    assert "key-of-this-server" not in typesafe[0].headers.get("authorization", "")


async def test_jev_gets_no_personal_data_when_the_guard_is_on(models, typesafe, fake_db):
    models({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"})

    await decide("Refund ann@example.com", ROUTE, pii_guard_config={"enabled": True, "pii_types": ["email"]})

    assert "ann@example.com" not in json.loads(typesafe[0].content)["state"]


@pytest.mark.parametrize("base_url", [None, "https://openrouter.ai/api/v1", "https://openrouter.ai/api/v1/"])
async def test_a_decision_model_at_openrouter_is_asked_at_its_decisions_api(models, typesafe, chat, fake_db, base_url):
    models({**OPENROUTER, "api_key": "or-key", "base_url": base_url})

    answer = (await decide("Refund ann@example.com", ROUTE, pii_guard_config={"enabled": True, "pii_types": ["email"]}))

    assert answer.answers["route"].choice == "billing" and not chat
    assert str(typesafe[0].url) == "https://openrouter.ai/api/v1/systemone"
    assert typesafe[0].headers["authorization"] == "Bearer or-key"
    body = json.loads(typesafe[0].content)
    assert body["model"] == "typesafe/jev-1.16" and "ann@example.com" not in body["state"]


@pytest.mark.parametrize(("base_url", "server_key", "sent"), [
    (None, "openrouter-key-of-this-server", "openrouter-key-of-this-server"),
    (None, None, "none"),
    ("https://openrouter.ai/api/v1", "openrouter-key-of-this-server", "none"),
    ("http://ollama:11434/v1", "openrouter-key-of-this-server", "none"),  # also at a model server of our own
])
async def test_openrouter_never_gets_the_typesafe_key_of_this_server(
    models, typesafe, fake_db, monkeypatch, base_url, server_key, sent,
):
    monkeypatch.setenv("TYPESAFE_API_KEY", "typesafe-key-of-this-server")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    if server_key:
        monkeypatch.setenv("OPENROUTER_API_KEY", server_key)
    monkeypatch.setattr("app.features.workflow.llm_provider.get_model_servers", lambda: ["http://ollama:11434"])
    models({**OPENROUTER, "base_url": base_url})

    await decide("Refund", ROUTE)

    assert typesafe[0].headers["authorization"] == f"Bearer {sent}"


async def test_a_decision_model_at_openrouter_is_not_asked_in_the_apps_own_network(models, typesafe, fake_db):
    models({**OPENROUTER, "api_key": "or-key", "base_url": "http://redis:6379/v1"})

    with pytest.raises(DecisionFailedError):
        await decide("Refund", ROUTE)

    assert not typesafe


async def test_the_vendor_before_the_name_is_not_sent_to_openrouter(models, typesafe, fake_db):
    models({**OPENROUTER, "name": "openrouter/typesafe/jev-1.16", "api_key": "or-key"})

    await decide("Refund", ROUTE)

    assert json.loads(typesafe[0].content)["model"] == "typesafe/jev-1.16"


async def test_any_chat_model_answers_in_its_place(models, chat, fake_db):
    """A chat model at OpenRouter, Azure, Ollama or any other vendor: the same typed answer."""
    models({"vendor_name": "openrouter", "name": "openai/gpt-4o-mini", "api_key": "or-key",
            "base_url": "https://openrouter.ai/api/v1", "type": "read_only"})

    answer = (await decide("Refund my last invoice", ROUTE)).answers["route"]

    assert answer.choice == "billing" and answer.confidence == pytest.approx(0.8)  # the adapter's: 0.9 ahead of 0.1
    assert (chat[0]["model"], chat[0]["api_key"]) == ("openrouter/openai/gpt-4o-mini", "or-key")


async def test_the_secondary_model_answers_when_the_primary_one_fails(models, chat, typesafe, fake_db):
    models({"vendor_name": "openrouter", "name": "cheap", "api_key": "k", "type": "read_only"},
           {"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"})
    chat.down = True

    answer = (await decide("Refund", ROUTE)).answers["route"]

    assert answer.choice == "billing" and len(typesafe) == 1


async def test_a_blocked_text_is_not_sent_to_the_next_model(models, chat, typesafe, fake_db):
    """The guard blocks the text for every model, so none of them gets it."""
    models({"vendor_name": "openrouter", "name": "cheap", "api_key": "k", "type": "read_only"},
           {"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"})
    guard = {"enabled": True, "pii_types": ["email"], "strategy": "block"}

    with pytest.raises(PIIDetectedError):
        await decide("Refund ann@example.com", ROUTE, pii_guard_config=guard)

    assert chat == [] and typesafe == []


async def test_without_a_decision_model_it_says_so(models, fake_db):
    models()
    with pytest.raises(NoDecisionModelError):
        await decide("Refund", ROUTE)


async def test_jev_is_no_chat_model(models, fake_db):
    from app.features.workflow.llm_provider import init_chat_llm_from_db

    with pytest.raises(ValueError, match="decision"):
        init_chat_llm_from_db({"vendor_name": "typesafe", "name": "jev-latest", "type": "read_only"})


# -- settings -----------------------------------------------------------------------------


async def test_a_decision_slot_takes_no_embedding_model(fake_db):
    fake_db.seed("llm_configs", {"id": "emb", "vendor_name": "openai", "name": "text-embedding-3", "type": "embedding"})
    with pytest.raises(WorkflowBuilderError, match="decision"):
        await settings_manager.update_system_settings({"primary_decision_config_id": "emb"})


@pytest.mark.parametrize("threshold", [-0.1, 1.5])
def test_the_threshold_is_a_probability(threshold):
    with pytest.raises(ValueError):
        UpdateSystemSettingsRequest(decision_confidence_threshold=threshold)


# -- the decision router ------------------------------------------------------------------


def workflow(router_config: dict, *targets: str) -> dict:
    nodes = [{"id": "s", "node_type": "start"}, {"id": "e", "node_type": "end"},
             {"id": "r", "node_type": "router", "name": "Triage", "config": {"router_type": "decision", **router_config}}]
    edges = [{"id": "sr", "source_id": "s", "target_id": "r"}]
    for name in targets:
        nodes.append({"id": name, "node_type": "transformer", "name": name, "description": f"Handles {name}",
                      "config": {"transform_type": "json"}})
        edges += [{"id": f"r{name}", "source_id": "r", "target_id": name}, {"id": f"{name}e", "source_id": name, "target_id": "e"}]
    return {"name": "W", "nodes": nodes, "edges": edges}


@pytest.fixture
def run(monkeypatch, fake_db, fake_redis):
    """Run a workflow on a message. Returns the steps that ran after the router."""
    saver = MemorySaver()

    async def give():
        return saver

    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", give)

    async def go(definition: dict, message: str = "Refund my invoice", *more) -> list[str]:
        compiled, _ = await workflow_compiler.compile_workflow("wf-1", definition)
        result = await compiled.ainvoke({"messages": [HumanMessage(message), *more]}, {"configurable": {"thread_id": "t"}})
        return [a.split(":")[0] for a in result.get("actions", []) if ":transformed:" in a]

    return go


async def test_the_router_takes_the_step_that_jev_chooses(models, typesafe, run):
    models({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"}, threshold=0.6)

    assert await run(workflow({}, "billing", "support")) == ["billing"]
    criteria = json.loads(typesafe[0].content)["questions"]["route"]["criteria"]
    assert set(criteria) == {"billing", "support"} and "Handles billing" in criteria["billing"]


async def test_an_unsure_answer_takes_the_route_for_it(models, typesafe, run):
    models({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"}, threshold=0.6)
    typesafe.confidence = 0.55

    assert await run(workflow({"low_confidence_route": "support"}, "billing", "support")) == ["support"]


async def test_the_router_can_be_surer_than_the_settings(models, typesafe, run):
    models({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"}, threshold=0.6)

    assert await run(workflow({"decision_threshold": 0.95, "low_confidence_route": "support"}, "billing", "support")) == ["support"]


async def test_without_a_decision_model_the_router_takes_its_fallback(models, run):
    models()
    assert await run(workflow({"low_confidence_route": "support"}, "billing", "support")) == ["support"]


async def test_an_unsure_answer_can_end_the_run(models, typesafe, run):
    models({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"}, threshold=0.6)
    definition = workflow({"low_confidence_route": "e"}, "billing")
    definition["edges"].append({"id": "re", "source_id": "r", "target_id": "e"})

    typesafe.confidence = 0.3
    assert await run(definition) == []


async def test_the_model_does_not_judge_a_note_of_the_app(models, typesafe, run):
    models({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"})
    note = AIMessage("[Sequential Evaluation] passed.", additional_kwargs={"agent": "_seq_evaluator"})

    await run(workflow({}, "billing", "support"), "Refund", note)

    assert json.loads(typesafe[0].content)["state"] == "Refund"


async def test_a_decision_router_needs_two_steps_to_choose_from(fake_db, fake_redis, monkeypatch):
    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", lambda: None)
    with pytest.raises(WorkflowCompilationError, match="Triage"):
        await workflow_compiler.compile_workflow("wf-1", workflow({}, "billing"))


async def test_a_fallback_must_be_one_of_its_steps(fake_db, fake_redis):
    with pytest.raises(WorkflowCompilationError, match="no longer exists"):
        await workflow_compiler.compile_workflow("wf-1", workflow({"low_confidence_route": "elsewhere"}, "billing", "support"))


# -- the screens --------------------------------------------------------------------------


async def test_a_builder_saves_jev_and_tests_it(client, as_role, fake_db, typesafe):
    as_role("Builder")
    fake_db.seed("llm_vendors", {"id": "v", "vendor_name": "typesafe", "model_name": "jev-latest", "modality": "decision"})
    saved = await client.post("/llm/configs", json={
        "vendor_name": "TypeSafe", "name": "jev-latest", "type": "decision", "api_key": "ts-key",
        "base_url": "https://my-foundry.example.com/typesafe",
    })
    assert saved.status_code == 201, saved.text
    typesafe.answer = "noul"

    tested = await client.post(f"/llm/configs/{saved.json()['id']}/test")

    assert tested.status_code == 200, tested.text
    assert tested.json()["status"] == "ok"
    assert str(typesafe[0].url) == "https://my-foundry.example.com/typesafe/v1/systemone"


async def test_a_builder_tests_a_decision_model_at_openrouter(client, as_role, models, fake_db, typesafe):
    as_role("Builder")
    [jev] = models({**OPENROUTER, "api_key": "or-key"})
    typesafe.answer = "noul"

    tested = await client.post(f"/llm/configs/{jev}/test")

    assert tested.status_code == 200, tested.text
    assert str(typesafe[0].url) == "https://openrouter.ai/api/v1/systemone"


async def test_the_log_of_a_failed_test_says_why(client, as_role, models, fake_db, monkeypatch):
    as_role("Builder")
    [jev] = models({"vendor_name": "typesafe", "name": "jev-latest", "api_key": "ts-key"})
    refuse = httpx2.MockTransport(lambda _: httpx2.Response(400, json={"error": {"message": "no such model\nINFO | forged " + "x" * 5000}}))
    monkeypatch.setattr(decision_service, "_TRANSPORT", refuse)
    logged = []
    monkeypatch.setattr(decision_service.logger, "error", lambda text, *args: logged.append(text % args))

    tested = await client.post(f"/llm/configs/{jev}/test")

    assert tested.status_code != 200
    assert len(logged) == 1 and "no such model" in logged[0]
    assert "\n" not in logged[0] and len(logged[0]) < 500  # the host that was entered here writes this text


async def test_the_settings_keep_the_decision_models(client, as_role, models, fake_db):
    as_role("Builder")
    [jev] = models({"vendor_name": "typesafe", "name": "jev-latest"})

    response = await client.put("/settings", json={"primary_decision_config_id": jev, "decision_confidence_threshold": 0.8})

    assert response.status_code == 200, response.text
    assert (response.json()["primary_decision_config_id"], response.json()["decision_confidence_threshold"]) == (jev, 0.8)
