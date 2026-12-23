"""Each finished call of a model has one line in the activity log, under the name of whoever made it."""

import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, START, StateGraph

from app.features.agents import deep_agent_orchestrator
from app.features.evaluation import task_judge
from app.features.observability import activity_manager
from app.features.tools import tool_playground
from app.features.workflow import agent_tester, chat_title_generator
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.features.workflow.node_factory import create_node_callable
from app.features.workflow_planner import planner
from app.graph.nodes.agent_node.llm_setup import build_llm
from app.graph.state import WorkflowState
from app.utils import model_calls
from app.utils.model_calls import NO_RUN, Caller, calls_of
from tests.features.approvals.agent_kit import agent_config, in_agent_node
from tests.features.approvals.conftest import team  # noqa: F401
from tests.features.llm.litellm_kit import answers, says

GPT = {"vendor_name": "openai", "name": "gpt-4o", "api_key": "sk-x"}
WRITER = Caller("node", "Writer", "Writer", "agent", "t-1", "wf-1", "Mails")
NOTE = ("create_note", '{"text": "x"}')


@pytest.fixture
def lines(fake_db):
    """Those of the calls, as (source, name, thread, all tokens)."""
    def read() -> list[tuple]:
        return [
            (row["source"], row["actor_name"], row["thread_id"], row["total_tokens"])
            for row in fake_db.rows("logger_activity") if row["event_type"] == "llm_response"
        ]

    return read


@pytest.fixture
def run(team, monkeypatch):  # noqa: F811
    """Let an agent of a workflow work, with a real model of the app and the tools of ``team``."""
    async def really(llm_config, **options):
        return init_chat_llm_from_db(llm_config, options.get("pii_guard_config"))

    in_agent_node(monkeypatch, build_llm=really)

    async def go(name="Writer", thread="t-1", **config):
        node = await create_node_callable("agent", agent_config(**{
            "node_type": "agent", "node_name": name, "graph_name": name, "llm_config": GPT, "skill_approval_configs": {},
            "_workflow_name": "Mails", **config,
        }))
        graph = StateGraph(WorkflowState)
        graph.add_node(name, node)
        graph.add_edge(START, name)
        graph.add_edge(name, END)
        return await graph.compile().ainvoke(
            {"messages": [HumanMessage("Go")], "thread_id": thread, "workflow_id": "wf-1", "workflow_name": "Mails"},
        )

    return go


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_an_agent_that_asks_three_times_has_three_lines(run, lines, fake_db, monkeypatch, mode):
    answers(monkeypatch, says("", NOTE, total_tokens=10), says("", NOTE, total_tokens=20), says("Done.", total_tokens=30))
    await run(execution_mode=mode)
    assert lines() == [("node", "Writer", "t-1", 10), ("node", "Writer", "t-1", 20), ("node", "Writer", "t-1", 30)]
    [row, *_] = [r for r in fake_db.rows("logger_activity") if r["event_type"] == "llm_response"]
    assert (row["workflow_id"], row["workflow_name"], row["node_name"], row["node_type"], row["model_name"]) == (
        "wf-1", "Mails", "Writer", "agent", "gpt-4o",
    )
    assert (row["prompt_tokens"], row["completion_tokens"]) == (1000, 100)
    assert row["started_at"] <= row["finished_at"]


async def test_the_judge_has_a_name_of_its_own_in_the_run_of_the_agent(run, lines, monkeypatch, fake_db):
    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")

    async def system_models():
        return [GPT]

    monkeypatch.setattr("app.features.settings.settings_manager.get_ordered_system_llm_configs", system_models)
    answers(monkeypatch, says("Text.", total_tokens=1), says('{"satisfied": false, "reason": "no", "retry_instruction": "x"}', total_tokens=2),
            says("Better.", total_tokens=3), says('{"satisfied": true, "reason": "ok"}', total_tokens=4))
    await run()
    writer, judge = ("node", "Writer", "t-1"), ("evaluation", "task_judge", "t-1")
    assert lines() == [(*writer, 1), (*judge, 2), (*writer, 3), (*judge, 4)]


async def test_a_judge_that_is_told_no_run_is_in_that_of_the_agent(lines, monkeypatch):
    async def system_models():
        return [GPT]

    monkeypatch.setattr("app.features.settings.settings_manager.get_ordered_system_llm_configs", system_models)
    answers(monkeypatch, says('{"satisfied": true, "reason": "ok"}'))
    with calls_of(WRITER):
        await task_judge.validate_agent_task(
            task_instruction="Write", agent_output="Text", tools_available=[], tools_used=[], original_query="q",
        )
    assert lines() == [("evaluation", "task_judge", "t-1", 1100)]


async def test_a_call_without_the_callbacks_of_its_run_counts_once(lines, monkeypatch):
    answers(monkeypatch, says("Hi"))
    with calls_of(WRITER):
        await init_chat_llm_from_db(GPT).ainvoke("Hi", config={"callbacks": []})
    assert lines() == [("node", "Writer", "t-1", 1100)]


@pytest.mark.parametrize("guard", [None, {"enabled": True, "strategy": "redact", "pii_types": ["email"], "apply_to_output": True}])
@pytest.mark.parametrize("way", ["ainvoke", "astream", "bound", "form"])
async def test_each_way_to_ask_counts_once(lines, monkeypatch, guard, way):
    answers(monkeypatch, says("Hello you"))
    llm = init_chat_llm_from_db(GPT, guard)
    with calls_of(WRITER):
        if way == "astream":
            assert "".join([chunk.content async for chunk in llm.astream([HumanMessage("Hi")])]) == "Hello you"
        elif way == "form":
            await llm.with_structured_output({"title": "F", "type": "object", "properties": {}}, include_raw=True).ainvoke([HumanMessage("Hi")])
        else:
            await (llm.bind(stop=["x"]) if way == "bound" else llm).ainvoke([HumanMessage("Hi")])
    assert lines() == [("node", "Writer", "t-1", 1100)]


async def test_googles_own_model_counts_under_the_name_its_price_is_saved_for(lines, fake_db, monkeypatch):
    async def gemini(self, *args, **kwargs):
        usage = {"input_tokens": 1_000_000, "output_tokens": 0, "total_tokens": 1_000_000}
        return ChatResult(generations=[ChatGeneration(message=AIMessage("Hi", usage_metadata=usage))])

    monkeypatch.setattr(ChatGoogleGenerativeAI, "_agenerate", gemini)
    fake_db.seed("llm_vendors", {
        "id": "p", "vendor_name": "vertex_ai", "model_name": "gemini-2.5-flash",
        "input_cost_per_million_tokens": 7, "output_cost_per_million_tokens": 0,
    })
    await init_chat_llm_from_db({**GPT, "vendor_name": "vertex_ai", "name": "gemini-2.5-flash"}).ainvoke("Hi")
    assert [row["total_cost"] for row in fake_db.rows("logger_activity")] == [7]


async def test_a_picture_counts_too(lines, monkeypatch):
    async def draw(**kwargs):
        return SimpleNamespace(
            data=[SimpleNamespace(b64_json="aa", url=None, revised_prompt="A cat")],
            usage=SimpleNamespace(input_tokens=5, output_tokens=50, total_tokens=55),
        )

    monkeypatch.setattr("litellm.aimage_generation", draw)
    llm = await build_llm({**GPT, "name": "gpt-image-1"}, makes_media=True)
    with calls_of(WRITER):
        await llm.ainvoke([HumanMessage("A cat")])
    assert lines() == [("node", "Writer", "t-1", 55)]


async def test_a_run_that_is_stopped_keeps_the_calls_that_were_over(run, lines, monkeypatch):
    waits = asyncio.Event()

    async def hangs():
        waits.set()
        await asyncio.Event().wait()

    answers(monkeypatch, says("", NOTE), says("", NOTE), hangs)
    running = asyncio.create_task(run())
    await waits.wait()
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    assert lines() == [("node", "Writer", "t-1", 1100)] * 2


async def test_a_stop_while_the_line_is_written_does_not_lose_it(lines, monkeypatch):
    answers(monkeypatch, says("Hi"))
    begun, may_go_on, real = asyncio.Event(), asyncio.Event(), activity_manager.log_event

    async def slow(**line):
        begun.set()
        await may_go_on.wait()
        return await real(**line)

    monkeypatch.setattr(activity_manager, "log_event", slow)
    with calls_of(WRITER):
        asking = asyncio.create_task(init_chat_llm_from_db(GPT).ainvoke("Hi"))
    await begun.wait()
    asking.cancel()
    await asyncio.gather(asking, return_exceptions=True)
    may_go_on.set()
    await asyncio.gather(*model_calls._saving)
    assert lines() == [("node", "Writer", "t-1", 1100)]


async def test_two_runs_at_once_are_not_mixed_up(run, lines, monkeypatch):
    asked = answers(monkeypatch, says("", NOTE), says("", NOTE), says("Done."))
    await asyncio.gather(run("Writer", "t-1"), run("Reader", "t-2"))
    found = lines()
    assert set(found) == {("node", "Writer", "t-1", 1100), ("node", "Reader", "t-2", 1100)}
    assert len(found) == len(asked) >= 3 and model_calls._caller.get() is None


async def test_the_one_who_asked_before_is_back_after_a_helper(lines, monkeypatch):
    answers(monkeypatch, says("Hi"))
    llm = init_chat_llm_from_db(GPT)
    with calls_of(WRITER):
        with calls_of(Caller("evaluation", "task_judge")):
            await llm.ainvoke("Hi")
        await llm.ainvoke("Hi")
    assert [line[:3] for line in lines()] == [("evaluation", "task_judge", "t-1"), ("node", "Writer", "t-1")]


async def test_a_call_outside_of_a_run_is_other_usage_and_no_run(lines, fake_db, monkeypatch):
    async def title_llm(_workflow_id):
        return init_chat_llm_from_db(GPT)

    monkeypatch.setattr(chat_title_generator, "_get_title_llm", title_llm)
    answers(monkeypatch, says("Hi", total_tokens=30))
    llm = init_chat_llm_from_db(GPT)
    with calls_of(WRITER):
        await llm.ainvoke("Hi")
    before = await activity_manager.get_usage_summary()
    await chat_title_generator.generate_chat_title("What is new?")
    await llm.ainvoke("Hi")
    after = await activity_manager.get_usage_summary()
    assert lines()[1:] == [("chat_title", "", NO_RUN, 30), ("other", "", NO_RUN, 30)]
    assert (before.total_tokens, before.total_runs, before.avg_tokens_per_run) == (30, 1, 30)
    assert (after.total_tokens, after.total_runs, after.avg_tokens_per_run) == (90, 1, 30)
    other = await activity_manager.get_usage_other()
    assert [(item.source_label, item.total_tokens) for item in other.data] == [("Chat Titles", 30), ("Other", 30)]
    assert [item.agent_name for item in (await activity_manager.get_usage_by_agent()).data] == ["Writer"]
    assert [item.run_count for item in (await activity_manager.get_usage_by_model()).data] == [1]


async def test_the_chat_of_an_agent_is_usage_of_that_agent_only(fake_db):
    def used(source: str, agent: str) -> dict:
        return {"event_type": "llm_response", "source": source, "node_name": agent, "total_tokens": 30, "created_at": "2026-12-22T10:00:00+00:00"}

    fake_db.seed("logger_activity", used("agent_testing", "Recruiter"), used("agent_testing", ""), used("chat_title", ""))
    agents, other = await activity_manager.get_usage_by_agent(), await activity_manager.get_usage_other()
    assert [(item.agent_name, item.total_tokens) for item in agents.data] == [("Recruiter", 30)]
    assert {item.source_label: item.total_tokens for item in other.data} == {"Agent Testing": 30, "Chat Titles": 30}


async def test_a_helper_in_a_run_works_for_the_agent(lines, monkeypatch):
    async def title_llm(_workflow_id):
        return init_chat_llm_from_db(GPT)

    monkeypatch.setattr(chat_title_generator, "_get_title_llm", title_llm)
    answers(monkeypatch, says("Hi"))
    with calls_of(WRITER):
        await chat_title_generator.generate_chat_title("What is new?")
    assert lines() == [("node", "Writer", "t-1", 1100)]


async def test_a_log_that_fails_does_not_fail_the_call(lines, monkeypatch, caplog):
    async def down(**_):
        raise ConnectionError("secret address")

    monkeypatch.setattr(activity_manager, "log_event", down)
    answers(monkeypatch, says("Hello"))
    with calls_of(WRITER):
        assert (await init_chat_llm_from_db(GPT).ainvoke("Hi")).content == "Hello"
    assert "ConnectionError" in caplog.text and "secret address" not in caplog.text


async def test_a_call_that_fails_has_no_line(lines, monkeypatch):
    async def down():
        raise ValueError("down")

    answers(monkeypatch, down)
    with pytest.raises(ValueError):
        await init_chat_llm_from_db(GPT).ainvoke("Hi")
    assert lines() == []


async def test_what_is_said_is_never_in_the_line(fake_db, monkeypatch):
    answers(monkeypatch, says("my secret answer"))
    await init_chat_llm_from_db(GPT).ainvoke("my secret question")
    assert "secret" not in repr(fake_db.rows("logger_activity"))


async def test_the_planner_of_a_plan_has_its_name(lines, monkeypatch):
    async def model():
        return init_chat_llm_from_db(GPT), GPT

    async def agents(**_):
        return [{"id": "a-1", "name": "Mailer"}]

    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", model)
    monkeypatch.setattr(deep_agent_orchestrator, "_build_agents_catalogue", agents)
    answers(monkeypatch, says('{"type": "plan", "steps": []}'))
    _ = [event async for event in deep_agent_orchestrator.make_plan("go", [], "u")]
    assert lines() == [("deep_agent_orchestrator", "deep_agent_planner", "deep-agent-plan-u", 1100)]


async def test_the_workflow_planner_has_its_name(lines, monkeypatch):
    async def model(priority):
        return GPT

    async def off():
        return False

    monkeypatch.setattr(planner, "get_system_llm_config", model)
    monkeypatch.setattr(planner, "is_sandbox_running", off)
    answers(monkeypatch, says("Which mailbox?"))
    _ = [event async for event in planner.plan_workflow("Sort my mail", [], None)]
    [(source, _, _, tokens)] = lines()
    assert (activity_manager._OTHER_SOURCE_LABELS[source], tokens) == ("Workflow Planner", 1100)


async def test_each_call_of_the_playground_counts(team, lines, monkeypatch):  # noqa: F811
    async def row(*_, **__):
        return {**GPT, "id": "t"}

    async def tools(*_, **__):
        return team.tools

    async def none(*_, **__):
        return []

    async def nobody(_skills):
        return lambda name: ""

    for name, value in {
        "_get_tool_config": row, "get_system_llm_config": row, "_load_tool_from_config": tools, "why_not_run": nobody,
        "get_fallback_llm_configs": none, "_dispatch_playground_memory_extraction": none,
    }.items():
        monkeypatch.setattr(tool_playground, name, value)
    answers(monkeypatch, says("A plan"), says("", NOTE), says("Done."))
    await tool_playground.run_playground("t", "go", user_id="")
    assert [line[:2] for line in lines()] == [("playground", "playground")] * 3
    assert len({line[2] for line in lines()}) == 1 and lines()[0][2].startswith("playground-t-")


async def test_how_full_the_context_was_is_told_by_the_longest_call(fake_db):
    """Each call is given the whole conversation again, so their sum says nothing about it."""
    for tokens in (100, 300, 200):
        await activity_manager.log_event(
            thread_id="t-1", event_type="llm_response", source="node", node_name="Writer", prompt_tokens=tokens,
        )
    [trace] = (await activity_manager.list_agent_traces("Writer")).data
    assert (trace.context_used_tokens, trace.prompt_tokens) == (300, 600)


async def test_the_chat_of_an_agent_counts_each_call_under_its_source(run, lines, fake_db, fake_redis, monkeypatch):
    fake_db.seed("standalone_agents", {
        "id": "00000000-0000-0000-0000-000000000001", "name": "Mailer",
        "config": agent_config(llm_config=GPT, skill_approval_configs={}),
    })
    for source, name in ((None, "agent_testing"), ("channel_general_assistant", "channel_general_assistant")):
        fake_db.tables.pop("logger_activity", None)
        answers(monkeypatch, says("", NOTE), says("Done."))
        events = [event async for event in agent_tester.run_standalone_agent_stream(
            "00000000-0000-0000-0000-000000000001", "go", f"t-{name}", source_override=source,
        )]
        assert events[-1]["type"] == "done", events
        assert lines() == [(name, "Mailer", f"t-{name}", 1100)] * 2
