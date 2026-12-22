"""What others see of an agent: its status while it works, its lines in the activity log, and its result."""

import asyncio
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.errors import NodeCancelledError
from langgraph.graph import END, START, StateGraph

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.workflow.node_factory import create_node_callable
from app.graph.state import WorkflowState
from app.utils.agent_status_bus import AgentStatusBus
from tests.features.approvals.agent_kit import agent_config, asks, call, in_agent_node
from tests.features.approvals.conftest import team  # noqa: F401

NOTE, MAIL = call("create_note", "c1", text="x"), call("send_mail", "c2", to="a@example.com")
WAITS = ("idle", "waiting for a reviewer")
THINKS, RESTS = ("thinking", ""), ("idle", "")


@pytest.fixture
def agent(team, fake_db):  # noqa: F811
    """Let an agent work in a graph of its own. ``agent.said`` holds each status, ``agent.logged`` each line of the log."""
    async def go(**config):
        bus, go.said, go.logged = AgentStatusBus(), [], []
        fake_db.tables.pop("logger_activity", None)
        fake_db.seed("llm_vendors", {
            "id": "m-1", "vendor_name": "openai", "model_name": "gpt-4o",
            "input_cost_per_million_tokens": 2.0, "output_cost_per_million_tokens": 10.0,
        })
        sub_id, _ = await bus.subscribe()
        queue = bus._subscribers[sub_id]
        node = await create_node_callable("agent", agent_config(**{
            "node_name": "Mailer", "graph_name": "mailer_1", "llm_config": {"vendor_name": "openai", "name": "gpt-4o"},
            "_status_bus": bus, "_node_id": "n-1", "_workflow_id": "wf-1", "_department_id": "d-1", "_workflow_name": "Mails", **config,
        }))
        graph = StateGraph(WorkflowState)
        graph.add_node("mailer_1", node)
        graph.add_edge(START, "mailer_1")
        graph.add_edge("mailer_1", END)
        try:
            return await graph.compile(checkpointer=MemorySaver()).ainvoke(
                {"messages": [HumanMessage("Go")], "thread_id": "t-1", "workflow_id": "wf-1"},
                {"configurable": {"thread_id": "t-1"}},
            )
        finally:
            while not queue.empty():
                event: Any = queue.get_nowait()
                assert (event.node_id, event.node_name, event.workflow_id, event.department_id) == ("n-1", "Mailer", "wf-1", "d-1")
                go.said.append((event.status, event.detail))
            go.logged = fake_db.rows("logger_activity")

    return go


def types(agent) -> list[str]:
    return [line["event_type"] for line in agent.logged]


def counted(text: str) -> AIMessage:
    usage = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}
    return AIMessage(text, usage_metadata=usage)


async def test_an_agent_that_is_done_says_so_step_by_step_and_what_it_cost(agent, team):  # noqa: F811
    team.says(asks(NOTE), counted("Done."))
    result = await agent(skill_approval_configs={})
    assert [status for status, _ in agent.said] == ["thinking", "doing", "thinking", "idle"]
    assert types(agent) == [
        "node_started", "llm_request", "llm_response", "tool_called", "tool_completed", "llm_response", "node_completed",
    ], "each call of the model has a line"
    of_the_node = [line for line in agent.logged if line["source"] == "node"]
    assert {(x["workflow_id"], x["workflow_name"], x["thread_id"], x["actor_name"], x["node_name"], x["node_type"]) for x in of_the_node} == {
        ("wf-1", "Mails", "t-1", "Mailer", "Mailer", "agent"),
    }
    started, asked, called, answered, done = of_the_node
    assert started["model_name"] != asked["model_name"] == called["model_name"] == answered["model_name"]
    assert (answered["prompt_tokens"], answered["completion_tokens"], answered["total_tokens"]) == (1000, 100, 1100)
    assert (answered["prompt_tokens_cost"], answered["completion_tokens_cost"], answered["total_cost"]) == (0.002, 0.001, 0.003)
    assert [line["total_tokens"] for line in (started, asked, called, done)] == [0, 0, 0, 0]
    for line in (called, answered, done):
        assert line["started_at"] <= line["finished_at"]
    assert result["invocations"] == {"mailer_1": 1} and result["actions"] == ["Mailer:success"]
    feedback = result["agent_feedback"]["mailer_1"]
    assert (feedback["status"], feedback["tools_used"]) == ("success", ["create_note"])
    assert feedback["tools_available"] == ["create_note", "delete_record", "searxng_search", "send_mail"]
    assert [m.additional_kwargs.get("agent") for m in result["messages"] if isinstance(m, AIMessage)] == ["Mailer", "Mailer"]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_an_agent_that_waits_for_a_reviewer_rests_and_is_not_logged_as_done(agent, team, mode):  # noqa: F811
    team.says(asks(MAIL))
    result = await agent(mode=mode, graph_name="mailer_1")
    assert "__interrupt__" in result and agent.said[0] == THINKS and agent.said[-1] == WAITS and RESTS not in agent.said
    assert types(agent)[:2] == ["node_started", "llm_request"] and "node_completed" not in types(agent)
    assert types(agent).count("llm_response") == 1, "the call that asks for the tool is paid"
    assert not result.get("actions") and not result.get("invocations")


async def test_the_second_attempt_is_seen_too(agent, team, monkeypatch):  # noqa: F811
    verdicts = [False, True]

    async def judge(**kwargs):
        return TaskValidationResult(satisfied=verdicts.pop(0), reason="thin", retry_instruction="Better", confidence=1.0)

    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")
    in_agent_node(monkeypatch, validate_agent_task=judge)
    team.says("Bad.", "Good.")
    await agent(skill_approval_configs={})
    assert types(agent) == [
        "node_started", "llm_request", "llm_response", "task_validation_failed", "llm_response", "task_validation_passed",
        "node_completed",
    ]
    assert agent.said == [THINKS, THINKS, RESTS], "it rests when it is really done"


async def test_so_is_a_second_attempt_that_waits_for_a_reviewer(agent, team, monkeypatch):  # noqa: F811
    async def judge(**kwargs):
        return TaskValidationResult(satisfied=False, reason="thin", retry_instruction="Better", confidence=1.0)

    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")
    in_agent_node(monkeypatch, validate_agent_task=judge)
    team.says("Bad.", asks(MAIL))
    result = await agent()
    assert "__interrupt__" in result and [t for t in types(agent) if t.startswith("task_")] == ["task_validation_failed", "task_validation_waits"]
    assert agent.said[:2] == [THINKS, THINKS] and agent.said[-1] == WAITS and RESTS not in agent.said


@pytest.mark.parametrize("broken,raised", [(RuntimeError, RuntimeError), (asyncio.CancelledError, NodeCancelledError)])
async def test_an_agent_that_breaks_off_does_not_seem_to_work_for_ever(agent, team, monkeypatch, broken, raised):  # noqa: F811
    """Here in its second attempt."""
    verdicts = [False]

    async def judge(**kwargs):
        if not verdicts:
            raise broken
        return TaskValidationResult(satisfied=verdicts.pop(), reason="thin", retry_instruction="Better", confidence=1.0)

    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")
    in_agent_node(monkeypatch, validate_agent_task=judge)
    team.says("Bad.", "Good.")
    with pytest.raises(raised):
        await agent(skill_approval_configs={})
    assert agent.said == [THINKS, THINKS, RESTS]


async def test_an_agent_that_failed_rests_too(agent, team):  # noqa: F811
    def down(_messages):
        raise ValueError("down")

    team.says(down)
    assert (await agent(skill_approval_configs={}))["actions"] == ["Mailer:failure:ValueError"] and agent.said == [THINKS, RESTS]


async def test_an_agent_at_its_limit_does_not_begin_to_report(agent, team):  # noqa: F811
    await agent(max_iterations=0)
    assert agent.said == [] and agent.logged == []


@pytest.mark.parametrize("model,status", [("gpt-4o", "success"), ("gpt-image-1", "failure")])
async def test_a_run_that_is_stopped_while_the_agent_sums_up_keeps_the_short_form(agent, team, monkeypatch, model, status):  # noqa: F811
    """A model for images that makes none has failed."""
    async def stopped(*args, **kwargs):
        raise asyncio.CancelledError

    in_agent_node(monkeypatch, build_agent_feedback=stopped)
    team.says(asks(NOTE), "Done.")
    result = await agent(skill_approval_configs={}, llm_config={"vendor_name": "openai", "name": model})
    assert result["messages"][-1].content == "Done." and types(agent)[-1] == "node_completed"
    assert result["agent_feedback"]["mailer_1"] == {
        "status": status, "result_summary": "", "handoff_output": "", "data_collected": [], "clarification_needed": "",
        "error_detail": "", "tools_available": ["create_note", "delete_record", "searxng_search", "send_mail"], "tools_used": [],
        "continuation_needed": False, "next_step_hint": "", "task_satisfied": True, "task_judge_reason": "",
        "judge_status": "evaluated", "outcome_unknown": [],
    }


async def test_the_files_it_made_and_a_summary_as_long_as_the_agent_says(agent, team, monkeypatch):  # noqa: F811
    async def load(*args, **kwargs):
        async def get_excel_download_link(file: str) -> str:
            return "[plan.xlsx](https://x.example/plan.xlsx)"

        return [StructuredTool.from_function(coroutine=get_excel_download_link, description="a link")], [], [], {}, []

    in_agent_node(monkeypatch, load_tools_and_instructions=load)
    team.says(asks(call("get_excel_download_link", "c1", file="plan.xlsx")), "The plan is ready. " * 20)
    result = await agent(skill_approval_configs={}, summary_max_len=50)
    [made] = result["generated_files"]
    assert (made["original_name"], made["file_url"]) == ("plan.xlsx", "https://x.example/plan.xlsx")
    assert 0 < len(result["agent_feedback"]["mailer_1"]["result_summary"]) < 100


async def test_each_tool_that_it_called_is_named_once_also_when_the_call_failed(agent, team):  # noqa: F811
    async def broken():
        raise ValueError("no such record")

    team.during["delete_record"] = broken
    team.says(asks(call("create_note", "c1"), call("delete_record", "c2", id="7")), asks(call("create_note", "c3", text="x")), "Done.")
    result = await agent(skill_approval_configs={})
    assert result["agent_feedback"]["mailer_1"]["tools_used"] == ["create_note", "delete_record"]
