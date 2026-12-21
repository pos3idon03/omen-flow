"""A run that failed after one of its agents may have done something: nothing of it goes on, and the person is told to check."""

import asyncio

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from openai import InternalServerError

from app.features.queue import worker
from app.features.workflow import deep_agent_runner, pause_gate, routing_agent, thread_lock, workflow_compiler, workflow_executor
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.agent_node.reviewed_calls import answer_call
from app.graph.nodes.agent_node.tool_execution import build_guard_data
from app.graph.state import WorkflowState
from app.utils.actions_begun import CHECK_FIRST, actions_begun, cut_off
from app.utils.errors import WorkflowExecutionError
from tests.features.approvals.agent_kit import (
    IN_APP,
    agent_config,
    asks,
    call,
    fills_in_forms,
    in_agent_node,
    now_in_agent_node,
    one_agent,
)
from tests.features.approvals.conftest import answer, flow, rows, run, team, work  # noqa: F401
from tests.features.approvals.test_deep_mode_asks import say
from tests.features.approvals.test_stop_and_shutdown import shut_down
from tests.features.channels.test_failed_runs import PAYLOAD, reply_job
from tests.features.channels.test_slack_events import pending_row, routed  # noqa: F401
from tests.features.channels.test_slack_restarts import interrupt_row  # noqa: F401
from tests.features.channels.conftest import no_decision_model  # noqa: F401

MAIL, NOTE = call("send_mail", "c1", to="a@example.com"), call("create_note", "n1", text="x")
NOTED, SENT = ("create_note", {"text": "x"}), ("send_mail", {"to": "a@example.com"})
FREE = {"skill_approval_configs": {}}


def down() -> InternalServerError:
    """As a provider's library raises it. The app's own sentence about it ends with "Please try again later"."""
    request = httpx.Request("POST", "https://llm.example")
    return InternalServerError("down", response=httpx.Response(503, request=request), body=None)


@pytest.fixture
def late(monkeypatch):
    """The agents fail with these errors, one each time, when they have done their work. With None they do not."""
    left: list[Exception | None] = []
    real = now_in_agent_node("feedback_of")

    async def feedback(*args, **kwargs):
        if left and (error := left.pop(0)):
            raise error
        return await real(*args, **kwargs)

    in_agent_node(monkeypatch, feedback_of=feedback)
    policy = workflow_compiler.AGENT_RETRY_POLICY._replace(initial_interval=0, jitter=False)
    monkeypatch.setattr(workflow_compiler, "AGENT_RETRY_POLICY", policy)
    return left


def has(messages, name) -> bool:
    return any(m.type == "tool" and m.name == name for m in messages)


def notes_then_mails(messages):
    """A model that does what it does not see done."""
    missing = next((c for c in (NOTE, MAIL) if not has(messages, c["name"])), None)
    return asks(missing) if missing else AIMessage("All right.")


def graph_of(flow, *rows_of_steps):  # noqa: F811
    """The steps of one row work at the same time."""
    builder, before = StateGraph(WorkflowState), [START]
    for steps in rows_of_steps:
        for name, step in steps.items():
            builder.add_node(name, step)
            for one in before:
                builder.add_edge(one, name)
        before = list(steps)
    for one in before:
        builder.add_edge(one, END)
    flow.compiled = builder.compile(checkpointer=MemorySaver())


async def noter():
    return await create_agent_node(agent_config(node_name="Noter", **FREE))


async def told_by(way, fake_redis) -> str:
    """What the person reads of a run that fails in this way to start it."""
    if way == "direct":
        with pytest.raises(WorkflowExecutionError) as failed:
            await say()
        return str(failed.value)
    assert (await workflow_executor.execute_workflow_to_stream("r1", "wf-1", "go", "t-1"))["status"] == "error"
    return fake_redis.events("r1")[-1]["message"]


# -- the questions of such a run ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("way", ["direct", "queue"])
async def test_the_question_of_another_agent_ends_with_it(flow, team, rows, late, fake_redis, way):  # noqa: F811
    """An answer would run the one that has written its note once more."""
    async def mailer(state):
        ask = build_guard_data("send_mail", MAIL["args"], "Mailer", IN_APP, "c1")
        await answer_call(MAIL, ask, interrupt(ask), None)

    graph_of(flow, {"mailer": mailer, "noter": await noter()})
    late.append(ValueError("odd"))
    team.says(asks(NOTE), "Noted.")
    said = await told_by(way, fake_redis)
    assert said.count("Please check before") == 1 and "try again" not in said
    assert team.ran == [NOTED] and rows("pending") == [] and not await pause_gate.waits("t-1")


@pytest.mark.parametrize("mode", ["solo", "deep_agent", "plan_execute", "crew"])
@pytest.mark.parametrize("error", [ConnectionError("down"), ValueError("odd")], ids=["engine", "run"])
async def test_what_was_done_before_a_pause_is_not_done_again(flow, team, rows, answer, late, monkeypatch, mode, error):  # noqa: F811
    """The engine tries a step again after the first of these errors, the run goes on after both."""
    fills_in_forms(monkeypatch, team.model, steps=["Do it"], next_member="Ann", instruction="Do it", finish=False)
    crew = {"crew_config": {"members": [{"name": "Ann", "role": "Clerk"}], "max_rounds": 1}}
    await flow.compile(one_agent(agent_config(mode, **crew)))
    team.says(*[notes_then_mails] * 12)
    assert (await say())["interrupted"]
    late.append(error)
    await answer("rejected")
    assert team.ran == [NOTED]


async def test_nor_what_a_subagent_had_done_before_it_paused(flow, team, rows, answer, late):  # noqa: F811
    await flow.compile(one_agent(agent_config("deep_agent")))
    task = call("task", "t1", description="Purple elephant", subagent_type="general-purpose")

    def model(messages):
        if any(m.type == "human" and "Purple elephant" in m.content for m in messages):  # the subagent
            return notes_then_mails(messages)
        return AIMessage("Told.") if has(messages, "task") else asks(task)

    team.says(*[model] * 12)
    assert (await say())["interrupted"]
    late.append(ConnectionError("down"))
    await answer("rejected")
    assert team.ran == [NOTED]


@pytest.mark.parametrize("does,again", [(NOTE, False), (call("searxng_search", "s1", text="x"), True)])
async def test_nor_what_a_subagent_did_that_was_over_before_the_pause(flow, team, rows, answer, late, does, again):  # noqa: F811
    """One that only read stops nothing."""
    await flow.compile(one_agent(agent_config("deep_agent")))
    task = call("task", "t1", description="Purple elephant", subagent_type="general-purpose")

    def model(messages):
        if any(m.type == "human" and "Purple elephant" in m.content for m in messages):
            return AIMessage("Over.") if has(messages, does["name"]) else asks(does)
        if not has(messages, "task") and not any("Over." in str(m.content) for m in messages):
            return asks(task)
        return AIMessage("Told.") if has(messages, "send_mail") else asks(MAIL)

    team.says(*[model] * 14)
    assert (await say())["interrupted"]
    late.append(ConnectionError("down"))
    result, _ = await answer("rejected")
    assert (result["status"] != "error") is again and (again or team.ran == [NOTED])


async def test_the_own_files_of_a_deep_agent_stop_nothing(flow, team, rows, answer, late):  # noqa: F811
    await flow.compile(one_agent(agent_config("deep_agent")))
    write = call("write_file", "w1", file_path="/a.txt", content="x")

    def model(messages):
        missing = next((c for c in (write, MAIL) if not has(messages, c["name"])), None)
        return asks(missing) if missing else AIMessage("All right.")

    team.says(*[model] * 12)
    assert (await say())["interrupted"]
    late.append(ConnectionError("down"))
    result, _ = await answer("rejected")
    assert result["status"] != "error" and late == []


async def test_what_earlier_agents_have_done_stops_no_second_try(flow, team, late):  # noqa: F811
    """A deep agent gets the messages of the run, also those of the agents before it."""
    reader = await create_agent_node(agent_config("deep_agent", node_name="Reader", **FREE))
    graph_of(flow, {"noter": await noter()}, {"reader": reader})
    team.says(asks(NOTE), "Noted.", *["Read."] * 2)
    late.extend([None, ConnectionError("down")])
    assert (await say())["response"] == "Read." and team.ran == [NOTED] and late == []


async def test_nor_do_results_that_it_is_given(team):  # noqa: F811
    """As of an agent that is started for the second time in a run."""
    names: list[str] = []
    token = actions_begun.set(names)
    given = [HumanMessage("go"), asks(NOTE), ToolMessage("worked", tool_call_id="n1", name="create_note"), HumanMessage("and now?")]
    team.says("Nothing.")
    await deep_agent_runner.run_deep_agent(
        messages=given, system_prompt="", llm=team.model, tool_map={tool.name: tool for tool in team.tools}, node_name="a",
        deep_config={}, review_tool=lambda tool: tool,
    )
    actions_begun.reset(token)
    assert names == []


@pytest.mark.parametrize("way", ["direct", "queue"])
@pytest.mark.parametrize("writes", [True, False])
async def test_a_run_that_is_cancelled_leaves_no_question_when_it_was_at_work(flow, team, rows, monkeypatch, way, writes):  # noqa: F811
    """As by a restart of the worker. When nothing was begun, the question still waits."""
    at_work = asyncio.Event()

    async def hangs(*_):
        at_work.set()
        await asyncio.sleep(30)

    async def mailer(state):
        ask = build_guard_data("send_mail", MAIL["args"], "Mailer", IN_APP, "c1")
        await answer_call(MAIL, ask, interrupt(ask), None)

    end, held = pause_gate.end_questions, []

    async def ends(thread_id, *note):
        held.append(not thread_lock.current(thread_id).released)
        return await end(thread_id, *note)

    monkeypatch.setattr(pause_gate, "end_questions", ends)
    team.during["create_note"] = hangs
    graph_of(flow, {"mailer": mailer, "noter": await noter() if writes else hangs})
    team.says(asks(NOTE))
    start = workflow_executor.execute_workflow("wf-1", "go", "t-1") if way == "direct" else (
        workflow_executor.execute_workflow_to_stream("r1", "wf-1", "go", "t-1"))
    task = asyncio.create_task(start)
    await asyncio.wait_for(at_work.wait(), 5)
    while not await pause_gate.waits("t-1"):
        await asyncio.sleep(0.01)
    await shut_down(task)
    assert team.ran == [NOTED] * writes and held == [True] * writes
    assert (len(rows("pending")), await pause_gate.waits("t-1")) == ((0, False) if writes else (1, True))


# -- what the person reads ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("way", ["direct", "queue"])
async def test_one_that_was_cut_off_while_it_sent_is_to_be_checked(flow, team, fake_redis, way):  # noqa: F811
    sending = asyncio.Event()

    async def hangs():
        sending.set()
        await asyncio.sleep(30)

    async def fails(state):
        await sending.wait()
        raise ValueError("odd")

    team.during["send_mail"] = hangs
    mailer = await create_agent_node(agent_config(node_name="Mailer", **FREE))
    graph_of(flow, {"mailer": mailer, "other": fails})
    team.says(asks(MAIL))
    said = await told_by(way, fake_redis)
    assert team.ran == [SENT] and "try again" not in said and "Please check before" in said


async def test_a_second_try_that_acts_and_fails_is_the_one_that_is_told(flow, team, late, fake_redis):  # noqa: F811
    left = [ValueError("odd")]

    async def first(state):
        if left:
            raise left.pop()
        return {}

    graph_of(flow, {"first": first}, {"noter": await noter()})
    late.append(ValueError("odd too"))
    team.says(asks(NOTE), "Noted.")
    said = await told_by("direct", fake_redis)
    assert team.ran == [NOTED] and "try again" not in said and "Please check before" in said


@pytest.fixture
async def failed(flow, team, late):  # noqa: F811
    """How a run ends whose agent wrote a note, and whose model then had a problem."""
    await flow.compile(one_agent(agent_config(**FREE)))
    late.append(down())
    team.says(asks(NOTE), "Noted.")
    with pytest.raises(WorkflowExecutionError) as failed:
        await say()

    async def fails(*args, **kwargs):
        raise failed.value

    return fails


async def test_a_channel_that_started_the_run_reads_it_too(failed, slack, fake_redis, fake_db, slack_channel, routed, monkeypatch):  # noqa: F811
    """There only sentences of the app go out, and the one about the model says to try again."""
    row = pending_row(slack_channel["id"], "C1:1.0:U9")
    row["payload"]["event_payload"] = PAYLOAD
    fake_db.seed("pending_route_selections", row)
    monkeypatch.setattr(workflow_executor, "execute_from_trigger", failed)
    await reply_job(slack, fake_redis)
    [said] = [p.text for p in slack.sent]
    assert "try again" not in said and "Please check before" in said


async def test_and_one_that_answered_its_question(failed, slack_channel, slack_api, interrupt_row, monkeypatch):  # noqa: F811
    monkeypatch.setattr(workflow_executor, "resume_workflow", failed)
    await routing_agent._answer_what_waits(slack_channel, slack_channel["id"], "slack", "C1:1.0:U9", "answer", {}, PAYLOAD)
    [said] = [p["text"] for p in slack_api.posts]
    assert "try again" not in said and "Please check before" in said


def test_the_note_about_an_approved_action_is_enough():
    note = "The approved action send_mail was at work when this was stopped."
    failure = cut_off(ValueError("odd"))
    assert workflow_executor.told_of_failure(failure, note) == f"Something went wrong.\n\n{note}"
    for more in ("", CHECK_FIRST):
        assert workflow_executor.told_of_failure(failure, more).count(CHECK_FIRST) == 1
    assert "before that" not in CHECK_FIRST, "it is also sent alone"


def test_the_general_texts_say_to_check_too():
    for text in (worker.RESTARTED_MESSAGE, worker.GENERIC_FAILURE_MESSAGE, routing_agent.RESUME_FAILED_MESSAGE):
        assert text.endswith("Please check what was done before you ask again.")
