"""An agent in deep agent mode asks before each guarded call, also inside its subagents."""

import asyncio

import pytest

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.workflow import deep_agent_runner, workflow_executor
from app.graph.nodes.agent_node import validation
from tests.features.approvals.agent_kit import IN_APP, agent_config, asks, call, one_agent
from tests.features.approvals.test_stop_and_shutdown import Gate, reached, shut_down

SEND = ("send_mail", {"to": "a@example.com"})
WARNING = "This action was interrupted and may already be partly done. Please check before approving."


@pytest.fixture
async def deep(flow, monkeypatch):
    """The workflow of ``flow``, whose agent is a deep agent."""
    async def saver():
        return flow.compiled.checkpointer

    if hasattr(deep_agent_runner, "get_async_postgres_saver"):
        monkeypatch.setattr(deep_agent_runner, "get_async_postgres_saver", saver)

    async def use(**config):
        return await flow.compile(one_agent(agent_config("deep_agent", **config)))

    await use()
    flow.use = use
    return flow


async def say(text="go"):
    return await workflow_executor.execute_workflow("wf-1", text, thread_id="t-1")


async def final(run) -> str:
    messages = (await run.state()).values["messages"]
    return next(m.content for m in reversed(messages) if m.type == "ai" and "Evaluation]" not in m.content)


async def test_a_guarded_call_waits_and_runs_once(deep, team, rows, answer):
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    assert (await say())["interrupted"] and team.ran == []
    asked = len(team.model.seen)
    result, row = await answer()
    assert "a@example.com" in row["description"] and row["interrupt_data"]["tool_call_id"] == "c1"
    assert team.ran == [SEND] and result["status"] == "completed" and await final(deep) == "All sent."
    assert len(team.model.seen) == asked + 1, "the turn that asked is not thought out again"


async def test_the_same_call_again_is_asked_again(deep, team, rows, answer):
    same = {"to": "a@example.com"}
    team.says(asks(call("send_mail", "c1", **same)), asks(call("send_mail", "c2", **same)), "Done.")
    await say()
    await answer()
    assert team.ran == [SEND] and len(rows("pending")) == 1
    await answer()
    assert team.ran == [SEND, SEND]


async def test_two_calls_in_one_turn_have_their_own_answers(deep, team, rows, answer):
    team.says(
        asks(call("send_mail", "c1", to="a@example.com"), call("delete_record", "c2", id="7"),
             call("create_note", "c3", text="hi")),
        "Done.",
    )
    await say()
    assert team.ran == [("create_note", {"text": "hi"})]
    decisions = {"send_mail": ("rejected", "Wrong address"), "delete_record": ("approved", None)}
    for _ in range(2):
        await answer(*decisions[rows("pending")[0]["interrupt_data"]["tool_name"]])
    assert team.ran == [("create_note", {"text": "hi"}), ("delete_record", {"id": "7"})]
    [rejected] = [t for t in team.told() if "rejected" in t]
    assert "Wrong address" in rejected and rows("pending") == []


async def test_a_subagent_asks_too(deep, team, rows, answer):
    team.says(
        asks(call("task", "t1", description="Send it", subagent_type="research-subtask")),
        asks(call("send_mail", "c1", to="a@example.com")), "I sent it.", "All sent.",
    )
    assert (await say())["interrupted"] and team.ran == []
    result, _ = await answer()
    assert team.ran == [SEND] and result["status"] == "completed" and await final(deep) == "All sent."


async def test_the_fallback_agent_asks_too(deep, team, rows, answer):
    """The plain agent that takes over when the deep agent says nothing."""
    team.says("", asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    assert (await say())["interrupted"] and team.ran == []
    await answer()
    assert team.ran == [SEND] and await final(deep) == "All sent."


async def test_the_tools_chosen_in_the_deep_agents_own_settings_are_asked(deep, team, rows, answer, slack):
    await deep.use(deep_agent_config={"interrupt_tools": ["create_note", "send_mail"]})
    team.says(asks(call("create_note", "c1", text="hi")), asks(call("send_mail", "c2", to="a@example.com")), "Done.")
    await say()
    assert team.ran == [] and len(slack.sent) == 0
    await answer()
    assert team.ran == [("create_note", {"text": "hi"})]
    assert len(slack.sent) == 1, "the settings of the skill still say where to ask"


async def test_unguarded_tools_need_no_reviewer(deep, team, rows):
    team.says(asks(call("create_note", "c1", text="hi")), "Noted.")
    result = await say()
    assert not result.get("interrupted") and rows() == [] and await final(deep) == "Noted."
    assert team.ran == [("create_note", {"text": "hi"})]


async def test_a_run_that_cannot_wait_refuses_guarded_tools(team):
    from app.graph.nodes.agent_node import create_agent_node

    node = await create_agent_node(agent_config("deep_agent", guard=IN_APP))
    team.says(
        asks(call("send_mail", "c1", to="a@example.com"), call("create_note", "c2", text="hi")), "Could not send.",
    )
    from langchain_core.messages import HumanMessage

    result = await node({"messages": [HumanMessage(content="go")]})
    assert team.ran == [("create_note", {"text": "hi"})] and result["messages"][-1].content == "Could not send."
    [refused] = [t for t in team.told() if "reviewer" in t]
    assert "cannot wait" in refused


async def test_the_second_attempt_after_a_failed_check_refuses(deep, team, rows, monkeypatch):
    """The check is made by a model and may end otherwise when it is repeated, so nothing may pause after it."""
    async def judge(**kwargs):
        return TaskValidationResult(satisfied=False, reason="no", retry_instruction="Send it", confidence=1.0)

    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true")
    monkeypatch.setattr(validation, "validate_agent_task", judge)
    await deep.use()
    team.says("Not yet.", asks(call("send_mail", "c1", to="a@example.com")), "I could not send it.")
    await say()
    assert team.ran == [] and rows() == [] and "reviewer" in team.told()[0]


async def test_an_action_that_was_cut_off_is_asked_again(deep, team, rows, work, client, answer):
    gate = team.during["send_mail"] = Gate()
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    await say()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    task = asyncio.create_task(work())
    await reached(gate)
    await shut_down(task)
    await work(job_try=2, again=True)
    assert rows("pending")[0]["description"].startswith(WARNING)
    team.during.clear()
    await answer()
    assert team.ran == [SEND, SEND] and await final(deep) == "All sent."
