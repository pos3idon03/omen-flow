"""Nothing in the app names a model of its own. What has none uses the primary one of the settings, with its address and key."""

import uuid

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.dal import llm_dal, settings_dal
from app.features.simulator import static_analyzer
from app.features.workflow import llm_provider, workflow_compiler, workflow_executor
from app.utils.template_content_extractor import extract_and_prepare_content

ADDRESS = "https://models.example/v1"
SECRET = "word of the provider"
NO_MODEL = [None, {}, {"llm": {"vendor_name": "gemini", "name": "  "}}]
DRAFT = AIMessage("The draft for ann@example.com", additional_kwargs={"agent": "writer"})


@pytest.fixture
def primary(fake_db):
    """Make a model the primary one of the settings."""
    def choose(name: str, key: str = "sk-main") -> None:
        config_id = str(uuid.uuid4())
        fake_db.seed("llm_configs", {
            "id": config_id, "vendor_name": "openrouter", "name": name, "type": "read_only", "status": "production",
            "api_key": llm_dal.encrypt_value(key), "base_url": ADDRESS, "max_tokens": 10, "temperature": 0.0,
        })
        fake_db.tables["system_settings"] = [{"id": "s", "primary_llm_config_id": config_id}]

    choose("main")
    return choose


@pytest.fixture
def asked(monkeypatch):
    """What the models were asked. Each answers "Tidy", or fails when ``asked.down`` is set."""
    class Asked(list):
        down = False

    asked = Asked()

    async def complete(**kwargs):
        asked.append(kwargs)
        if asked.down:
            raise RuntimeError(SECRET)
        return {"choices": [{"message": {"role": "assistant", "content": "Tidy"}}], "usage": {}}

    monkeypatch.setattr("litellm.acompletion", complete)
    return asked


def used(call: dict) -> tuple:
    return call["model"], call["api_base"], call["api_key"]


MAIN = ("openrouter/main", ADDRESS, "sk-main")


# -- a person who reviews -----------------------------------------------------------------


@pytest.fixture
def review(monkeypatch):
    """Run a workflow of one human node up to its question. Returns what the reviewer sees, and the answer to send."""
    saver = MemorySaver()

    async def give():
        return saver

    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", give)

    async def run(config: dict):
        compiled, _ = await workflow_compiler.compile_workflow("wf-1", {
            "name": "A", "nodes": [
                {"id": "s", "node_type": "start"}, {"id": "h", "node_type": "human", "name": "Boss", "config": config},
                {"id": "e", "node_type": "end"},
            ],
            "edges": [{"id": "1", "source_id": "s", "target_id": "h"}, {"id": "2", "source_id": "h", "target_id": "e"}],
        })
        thread = {"configurable": {"thread_id": "t"}}
        await compiled.ainvoke({"messages": [DRAFT], "thread_id": "t", "workflow_id": "wf-1"}, thread)
        [question] = (await compiled.aget_state(thread)).interrupts

        async def answer(text: str) -> dict:
            return await compiled.ainvoke(Command(resume=text), thread)

        return question.value["content"], answer

    return run


@pytest.mark.parametrize("config", [{}, *({"llm_config": nothing} for nothing in NO_MODEL)])
async def test_what_a_reviewer_reads_is_laid_out_by_the_primary_model(primary, asked, review, config):
    seen, answer = await review(config)
    assert seen == "Tidy" and [used(call) for call in asked] == [MAIN]
    assert (await answer("Fine"))["messages"][-1].content == "Fine"


async def test_the_reviewer_reads_it_as_it_is_when_that_model_fails(primary, asked, review, caplog):
    asked.down = True
    assert (await review({}))[0] == DRAFT.content
    assert asked and SECRET not in caplog.text


async def test_and_when_it_cannot_be_used(primary, asked, review):
    primary("main", key="os.environ/OTHER")
    assert (await review({}))[0] == DRAFT.content
    assert asked == []


# -- the summary of a template ------------------------------------------------------------


LONG = b"# Offer\n\n" + b"Write to ann@example.com about it. " * 600


async def test_a_long_template_is_summed_up_by_the_primary_model(primary, asked):
    assert await extract_and_prepare_content(LONG, "offer.md", "Offer") == "# Offer\n\nTidy"
    assert [used(call) for call in asked] == [MAIN]


async def test_it_gets_no_personal_data_when_the_server_guards_it(primary, asked, monkeypatch):
    monkeypatch.setenv("PII_GUARD_ENABLED", "true")
    await extract_and_prepare_content(LONG, "offer.md", "Offer")
    assert asked and "ann@example.com" not in str(asked)


@pytest.mark.parametrize("why", ["it fails", "its key is refused"])
async def test_the_template_stays_whole_when_that_model(primary, asked, caplog, why):
    asked.down = why == "it fails"
    if not asked.down:
        primary("main", key="os.environ/OTHER")
    text = await extract_and_prepare_content(LONG, "offer.md", "Offer")
    assert text.count("ann@example.com") == 600
    assert bool(asked) is asked.down and SECRET not in caplog.text


# -- all the others -----------------------------------------------------------------------


@pytest.mark.parametrize("nothing", [*NO_MODEL, {"vendor_name": "gemini", "name": " \t"}, {"llm": {"name": " "}, "api_key": "sk-own"}])
async def test_a_blank_name_is_no_model(primary, nothing):
    model = await llm_provider.model_in_use(nothing)
    assert (model["name"], model["base_url"], model["api_key"]) == ("main", ADDRESS, "sk-main")


async def test_another_primary_model_is_used_from_the_next_run_on(primary, monkeypatch):
    """A compiled workflow is kept, with its models."""
    compiled = []

    async def manifest(workflow_id):
        return {"nodes": []}

    async def compile_it(workflow_id, manifest):
        compiled.append(workflow_id)
        return object(), manifest

    monkeypatch.setattr("app.features.workflow.workflow_manager.get_manifest", manifest)
    monkeypatch.setattr(workflow_executor, "compile_workflow", compile_it)
    monkeypatch.setattr(workflow_executor.reviewer_questions, "has_checkpointer", lambda graph: True)
    monkeypatch.setattr(workflow_executor, "_compiled_cache", {})
    other = await llm_dal.create_llm_config({"id": str(uuid.uuid4()), "vendor_name": "mistral", "name": "other", "api_key": ""})
    for _ in range(2):
        await workflow_executor._get_or_compile("wf-1")
    assert len(compiled) == 1
    await settings_dal.upsert_settings({"primary_llm_config_id": other["id"]})
    await workflow_executor._get_or_compile("wf-1")
    assert len(compiled) == 2


@pytest.mark.parametrize("nothing", NO_MODEL)
async def test_an_agent_without_a_model_is_no_finding(nothing):
    config = {"name": "Writer", "node_name": "Writer", "llm_config": nothing}
    agent = await static_analyzer.analyze_agent(config)
    workflow = await static_analyzer.analyze_workflow({
        "nodes": [{"id": "a", "node_type": "agent", "config": config}, {"id": "e", "node_type": "end", "config": {}}],
        "edges": [{"source_id": "a", "target_id": "e"}],
    })
    assert "model" not in " ".join(issue.message for issue in [*agent.issues, *workflow.issues])
