"""Without a model, or with one that cannot chat, an agent uses the primary model of the settings. All of it goes by that one."""

import uuid
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from app.dal import llm_dal
from app.features.settings import settings_manager
from app.features.workflow import agent_tester, node_tester, workflow_compiler
from app.graph.nodes import final_response_node
from app.graph.nodes.agent_node import factory as agent_factory
from app.graph.nodes.agent_node import llm_setup
from app.graph.nodes.supervisor_node import factory as supervisor_factory
from app.utils.llm_compat import adapter_for, base, detect_vendor
from app.utils.llm_compat.gemini_adapter import GeminiAdapter
from tests.features.llm.litellm_kit import answers, says

NODES = [agent_factory.create_agent_node, supervisor_factory.create_supervisor_node]
MAIN, SECOND = ("openrouter", "main"), ("mistral", "second")


def flat(vendor: str, name: str) -> dict:
    return {"vendor_name": vendor, "name": name}


def inline(vendor: str, name: str) -> dict:
    return {"llm": flat(vendor, name), "temperature": 0.5}


@pytest.fixture
def save(fake_db):
    """Store a model. Returns its id."""
    async def save(vendor: str, name: str, kind: str = "read_only") -> str:
        row = await llm_dal.create_llm_config({
            "id": str(uuid.uuid4()), **flat(vendor, name), "type": kind, "status": "production",
            "api_key": "sk-saved", "base_url": None, "max_tokens": 10, "temperature": 0.0,
        })
        return row["id"]

    return save


@pytest.fixture
async def settings(fake_db, save):
    """The primary and the secondary model of the settings."""
    fake_db.seed("system_settings", {
        "id": "s", "primary_llm_config_id": await save(*MAIN), "secondary_llm_config_id": await save(*SECOND),
    })


@pytest.fixture
def built(monkeypatch):
    """Build a node. Returns the vendor it is written for, the model it asks first, and those it asks when that fails."""
    real_model = base.ChatLiteLLM

    async def build(create, llm_config) -> tuple:
        names, seen = create.__globals__, {}

        def adapter(llm_config, real=names["adapter_for"]):
            seen["vendor"] = detect_vendor(llm_config)
            return real(llm_config)

        async def fallbacks(real=names["resolve_fallback_llm_rows"], **kwargs):
            seen["fallbacks"] = await real(**kwargs)
            return seen["fallbacks"]

        def model(**kwargs):
            seen.setdefault("model", kwargs["model"])
            return real_model(**kwargs)

        monkeypatch.setitem(names, "adapter_for", adapter)
        monkeypatch.setitem(names, "resolve_fallback_llm_rows", fallbacks)
        monkeypatch.setattr(base, "ChatLiteLLM", model)
        await create({"llm_config": llm_config})
        return seen["vendor"], seen["model"], [row["name"] for row in seen["fallbacks"]]

    return build


@pytest.mark.parametrize("create", NODES)
@pytest.mark.parametrize("nothing", [None, {}, {"llm": {}, "temperature": 0.5}])
async def test_without_a_model_it_is_the_primary_one_which_is_not_its_own_fallback(settings, built, create, nothing):
    assert await built(create, nothing) == ("openrouter", "openrouter/main", ["second"])


@pytest.mark.parametrize("create", NODES)
@pytest.mark.parametrize("kind", ["embedding", "ocr", "audio"])
@pytest.mark.parametrize("named", [flat, inline, "by its id"])
async def test_so_it_is_with_a_model_that_cannot_chat(settings, save, built, create, kind, named):
    saved = await save("gemini", "gemini-embedding-001", kind)
    llm_config = {"config_id": saved} if named == "by its id" else named("gemini", "gemini-embedding-001")
    assert await built(create, llm_config) == ("openrouter", "openrouter/main", ["second"])


@pytest.mark.parametrize("create", NODES)
@pytest.mark.parametrize("named", [flat, inline])
async def test_a_model_of_its_own_stays_and_is_not_its_own_fallback(settings, built, create, named):
    assert await built(create, named(*SECOND)) == ("mistral", "mistral/second", ["main"])


@pytest.mark.parametrize(("settled", "own"), [("gpt-4o", "openai/gpt-4o"), ("openai/gpt-4o", "gpt-4o"), ("GPT-4o", "OpenAI/gpt-4o")])
async def test_nor_when_its_name_is_written_with_the_vendor(fake_db, save, built, settled, own):
    fake_db.seed("system_settings", {
        "id": "s", "primary_llm_config_id": await save("openai", settled), "secondary_llm_config_id": await save(*SECOND),
    })
    assert (await built(agent_factory.create_agent_node, flat("openai", own)))[2] == ["second"]


async def test_without_a_model_to_leave_out_all_of_the_settings_are_there(settings):
    assert [row["name"] for row in await settings_manager.get_fallback_llm_configs()] == ["main", "second"]


@pytest.mark.parametrize("named", [flat, inline])
async def test_an_agent_that_makes_images_keeps_its_model_and_a_supervisor_does_not(settings, save, built, named):
    await save("gemini", "gemini-2.5-flash-image", "image_generation")
    llm_config = named("gemini", "gemini-2.5-flash-image")
    agent, supervisor = [await built(create, llm_config) for create in NODES]
    assert agent == ("gemini", "gemini/gemini-2.5-flash-image", ["main", "second"])
    assert supervisor == ("openrouter", "openrouter/main", ["second"])


SERVER = "https://models.example/v1"


@pytest.mark.parametrize(("vendor", "name", "address", "asked"), [
    ("openrouter", "openai/gpt-image-1", None, None), ("openrouter", "openai/gpt-image-1", "https://openrouter.ai/api/v1", None),
    ("azure", "gpt-image-1", None, None), ("azure", "gpt-image-1", "https://me.openai.azure.com/openai/v1", "openai/gpt-image-1"),
    ("hosted_vllm", "gpt-image-1", SERVER, "openai/gpt-image-1"), ("OpenAI", "gpt-image-1", None, "openai/gpt-image-1"),
    ("", "gpt-image-1", None, "openai/gpt-image-1"), ("", "azure/gpt-image-1", None, "azure/gpt-image-1"),
])
async def test_the_key_of_another_vendor_is_not_sent_to_openai_to_draw(monkeypatch, vendor, name, address, asked):
    """Only a server that somebody names can have the same way to draw as OpenAI. OpenRouter draws in its chat."""
    sent = []

    async def draw(**kwargs):
        sent.append((kwargs["model"], kwargs.get("api_base")))
        return SimpleNamespace(data=[])

    monkeypatch.setattr("litellm.aimage_generation", draw)
    model = await llm_setup.build_llm({**flat(vendor, name), "base_url": address, "api_key": "sk-own"}, is_image_model=True)
    if asked:
        await model.ainvoke([HumanMessage("A lion")])
        assert sent == [(asked, address)]
    else:
        assert model.model == f"{vendor}/{name}"


async def test_the_last_answer_of_a_supervisor_is_written_by_the_same_model(settings, save):
    """Such a workflow could not be started at all."""
    await save("gemini", "gemini-embedding-001", "embedding")
    for llm_config in (None, inline("gemini", "gemini-embedding-001")):
        assert (await final_response_node._build_llm(llm_config)).model == "openrouter/main"


@pytest.mark.parametrize("named", [flat, inline, "by its id", "none"])
async def test_a_supervisor_is_told_which_agent_makes_images(fake_db, save, monkeypatch, named):
    makes_images = await save("gemini", "gemini-2.5-flash-image", "image_generation")
    fake_db.seed("system_settings", {"id": "s", "primary_llm_config_id": await save(*MAIN)})
    llm_config = {
        "by its id": {"config_id": makes_images}, "none": {},
    }.get(named) if isinstance(named, str) else named("gemini", "gemini-2.5-flash-image")
    told = {}

    async def node(kind, config):
        told.update({kind: config.get("agent_manifest")})
        return lambda state: state

    monkeypatch.setattr(workflow_compiler, "create_node_callable", node)
    nodes = [
        {"id": "s", "node_type": "supervisor", "name": "Boss", "config": {}},
        {"id": "a", "node_type": "agent", "name": "Painter", "config": {"llm_config": llm_config}},
    ]
    await workflow_compiler.compile_workflow("wf-1", {
        "name": "A", "nodes": nodes, "edges": [{"id": "e", "source_id": "s", "target_id": "a"}],
    })
    assert [agent["llm_model"] for agent in told["supervisor"]] == ["main" if named == "none" else "gemini-2.5-flash-image"]


# -- the vendor ---------------------------------------------------------------------------


@pytest.mark.parametrize(("llm_config", "vendor"), [
    ({}, ""), (None, ""), (flat("", "gpt-4o"), ""), (inline("", "gpt-4o"), ""), (flat("", "openai/gpt-4o"), "openai"),
    (flat("", "Gemini-2.5-flash"), "gemini"), (flat("", "gemini/gemini-2.5-flash"), "gemini"),
    (flat("", "vertex_ai/gemini-2.5-flash"), "vertex_ai"), (flat("OpenRouter", "google/gemini-2.5-flash"), "openrouter"),
])
def test_only_what_is_gemini_is_taken_for_it(llm_config, vendor):
    assert detect_vendor(llm_config) == vendor


def test_a_model_of_an_unknown_vendor_is_asked_in_the_usual_way():
    assert not isinstance(adapter_for({}), GeminiAdapter)


@pytest.mark.parametrize("create", NODES)
async def test_the_model_of_the_environment_needs_no_vendor(fake_db, monkeypatch, built, create):
    monkeypatch.setenv("LLM_MODEL", "gpt-4o")
    assert await built(create, {}) == ("", "gpt-4o", [])


# -- what a test run is logged as ---------------------------------------------------------


@pytest.fixture(params=["agent", "node"])
def logged(request, fake_db, fake_redis, monkeypatch):
    """Let an agent run in its test, with a model that uses a million tokens each way. Returns the model and the cost
    that were recorded."""
    answers(monkeypatch, says("Hi", prompt_tokens=1_000_000, completion_tokens=1_000_000, total_tokens=2_000_000))
    agent_id = str(uuid.uuid4())

    async def log(llm_config) -> tuple:
        row = {"id": agent_id, "name": "a", "config": {"llm_config": llm_config, "strategy": "none", "execution_mode": "solo"}}
        if request.param == "agent":
            fake_db.seed("standalone_agents", row)
            events = agent_tester.run_standalone_agent_stream(agent_id, "Hi", "t")
        else:
            fake_db.seed("nodes", {**row, "node_type": "agent"})
            events = node_tester.run_agent_node_test_stream(agent_id, "Hi")
        told = [event async for event in events]
        lines = [event for event in fake_db.rows("logger_activity") if event["source"] == f"{request.param}_testing"]
        assert lines, told
        assert {(x["event_type"], x["node_name"]) for x in lines} == {("llm_response", "a")}
        return lines[0]["model_name"], lines[0]["total_cost"]

    for cost, (vendor, name) in enumerate([MAIN, SECOND, ("gemini", "gemini-2.5-flash-image")], 1):
        fake_db.seed("llm_vendors", {
            "id": str(uuid.uuid4()), "vendor_name": vendor, "model_name": name,
            "input_cost_per_million_tokens": cost, "output_cost_per_million_tokens": 0,
        })
    return log


@pytest.mark.parametrize("nothing", [None, {}])
async def test_a_test_run_without_a_model_is_logged_under_the_primary_one(settings, logged, nothing):
    assert await logged(nothing) == ("main", 1.0)


async def test_so_is_one_whose_model_cannot_chat(settings, save, logged):
    await save("gemini", "gemini-embedding-001", "embedding")
    assert await logged(inline("gemini", "gemini-embedding-001")) == ("main", 1.0)


@pytest.mark.parametrize("named", [flat, inline, "by its id"])
async def test_a_test_run_is_logged_under_the_model_of_the_agent(settings, save, logged, named):
    llm_config = {"config_id": await save(*SECOND)} if named == "by its id" else named(*SECOND)
    assert await logged(llm_config) == ("second", 2.0)


async def test_a_test_run_that_makes_images_is_logged_under_its_model(settings, save, logged):
    await save("gemini", "gemini-2.5-flash-image", "image_generation")
    assert await logged(inline("gemini", "gemini-2.5-flash-image")) == ("gemini-2.5-flash-image", 3.0)


async def test_a_model_without_a_vendor_is_not_logged_as_free(fake_db, monkeypatch, logged):
    """The price that LiteLLM knows for the name is used, as before."""
    monkeypatch.setenv("LLM_MODEL", "gpt-4o")
    name, cost = await logged({})
    assert name == "gpt-4o" and cost > 0
