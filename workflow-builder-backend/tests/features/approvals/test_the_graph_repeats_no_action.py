"""LangGraph repeats a step that failed, by its retry policy. Not one that has carried out an approved action."""

import pytest

from app.features.approvals import approval_resume
from app.features.workflow import workflow_compiler, workflow_executor
from app.graph.nodes.agent_node import reviewed_calls, reviewed_tool
from tests.features.approvals.agent_kit import agent_config, asks, call, in_agent_node, now_in_agent_node, one_agent
from tests.features.approvals.test_a_stopped_run_never_acts import MAIL, PARTLY, SEND
from tests.features.approvals.test_nobody_asked import statuses


@pytest.fixture
async def agent(flow, monkeypatch):
    """The agent of a workflow. Returns how often its step failed as it ended; ``agent.times`` is how often it will."""
    policy = workflow_compiler.AGENT_RETRY_POLICY._replace(initial_interval=0, jitter=False)
    monkeypatch.setattr(workflow_compiler, "AGENT_RETRY_POLICY", policy)
    real, failed = now_in_agent_node("build_agent_feedback"), []

    async def fail(*args, **kwargs):
        if len(failed) < agent.times:
            failed.append(1)
            raise RuntimeError("purple elephant")
        return await real(*args, **kwargs)

    async def agent(mode: str):
        await flow.compile(one_agent(agent_config(mode)))
        in_agent_node(monkeypatch, build_agent_feedback=fail)
        return failed

    agent.times = 1
    return agent


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_step_that_acted_is_not_repeated(agent, flow, team, rows, answer, fake_redis, mode):
    failed = await agent(mode)
    agent.times = 9
    team.says(asks(call("send_mail", "c1", **MAIL)), *["Done."] * 9)
    await workflow_executor.execute_workflow("wf-1", "go", "t-1")
    result, row = await answer()
    assert team.ran == [SEND] and len(failed) == 1, "the step was tried again"
    assert result["status"] == "error" and statuses(rows) == ["approved"]
    assert PARTLY in fake_redis.events(approval_resume.run_id_of(row))[-1]["message"]
    assert not (await flow.state()).interrupts


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_an_action_of_the_step_that_fails_by_itself(agent, flow, team, rows, answer, monkeypatch, mode):
    """The failure comes out of the call, after the tool has worked."""
    await agent(mode)
    agent.times = 0
    real, calls = reviewed_calls.answer_call, []

    async def fail(*args):
        calls.append(await real(*args))
        raise RuntimeError("purple elephant")

    for module in (reviewed_calls, reviewed_tool):
        monkeypatch.setattr(module, "answer_call", fail)
    team.says(asks(call("send_mail", "c1", **MAIL)), *["Done."] * 9)
    await workflow_executor.execute_workflow("wf-1", "go", "t-1")
    await answer()
    assert team.ran == [SEND] and len(calls) == 1 and statuses(rows) == ["approved"]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_step_without_an_approved_action_is_still_repeated(agent, flow, team, mode):
    failed = await agent(mode)
    team.says("Done.", "Done again.")
    out = await workflow_executor.execute_workflow("wf-1", "go", "t-1")
    assert out["response"] == "Done again." and failed == [1]


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_step_whose_action_was_rejected_runs_nothing(agent, flow, team, rows, answer, mode):
    await agent(mode)
    team.says(asks(call("send_mail", "c1", **MAIL)), *["All right."] * 9)
    await workflow_executor.execute_workflow("wf-1", "go", "t-1")
    await answer("rejected")
    assert team.ran == [] and "approved" not in statuses(rows)
