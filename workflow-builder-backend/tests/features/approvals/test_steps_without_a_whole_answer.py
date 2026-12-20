"""A step whose agent came to an end without a whole answer has failed, and the plan says so."""

import re

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.features.simulator.mock_tool_provider import MockCodeExecutor
from app.features.workflow.agent_text import (
    CUT_OFF,
    NO_ANSWER,
    NO_DEEP_RESPONSE,
    NO_RESPONSE,
    is_no_answer,
    note,
    unfinished,
)
from app.graph.nodes import code_exec_agent
from tests.features.agents.test_both_attempts_in_each_mode import (
    CALLS,
    CREW,
    DEBATE,
    each_mode,
)
from tests.features.approvals.agent_kit import call, fills_in_forms
from tests.features.approvals.test_plans_ask import SEND, plan, three_steps  # noqa: F401

HALF = "Now building the 3-slide client deck."
EMPTY = [AIMessage("")] * 4  # more than a mode asks again


def ended(text: str, why: str = "length", key: str = "finish_reason", **more) -> AIMessage:
    return AIMessage(text, response_metadata={key: why}, **more)


def has_run(step: int, messages: list) -> bool:
    """Whether the agent is told that this step was before its own."""
    return bool(re.search(rf"- Step {step} \([^)]*\), has run: ", str(messages)))


def told(plan, kind: str) -> list[dict]:  # noqa: F811
    return [event for event in plan.events() if event["type"] == kind]


@pytest.fixture
def mode_of(plan, team, fake_db, monkeypatch):  # noqa: F811
    """Give the agent of the plan this mode."""
    fills_in_forms(monkeypatch, team.model, steps=["Look at it"], next_member="Ann", instruction="Look", finish=False)
    monkeypatch.setattr(code_exec_agent, "CodeExecutor", MockCodeExecutor)

    def use(mode: str) -> None:
        fake_db.rows("standalone_agents")[0]["config"] |= {
            "execution_mode": mode, "crew_config": CREW, "debate_config": DEBATE, "skill_approval_configs": {},
        }

    return use


@each_mode
async def test_one_that_was_cut_off_fails_in_each_mode(plan, team, mode_of, mode):  # noqa: F811
    """And the next one is told what it had said. Only the last answer of each step counts."""
    mode_of(mode)
    before = [ended("Looking.", "stop")] * (CALLS[mode] - 1)
    team.says(*before, ended(HALF), *[ended("Fine.", "stop")] * (2 * CALLS[mode]))
    assert (await plan())["summary"] == "Completed 2 of 3 steps."
    assert told(plan, "step_error") == [{"type": "step_error", "step": 1, "content": CUT_OFF}]
    assert [event["step"] for event in told(plan, "step_done")] == [2, 3]
    assert told(plan, "done")[0]["completed_count"] == 2
    next_task = str(team.model.seen[CALLS[mode]])
    assert CUT_OFF.split("'")[0] in next_task and HALF in next_task


@pytest.mark.parametrize("mode", [mode for mode, calls in CALLS.items() if calls > 1])
async def test_an_earlier_answer_that_was_cut_off_does_not_matter(plan, team, mode_of, mode):  # noqa: F811
    mode_of(mode)
    team.says(*([*[ended(HALF)] * (CALLS[mode] - 1), ended("Fine.", "stop")] * 3))
    assert (await plan())["summary"] == "All 3 steps completed."


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_one_without_an_answer_fails(plan, team, mode_of, mode):  # noqa: F811
    mode_of(mode)

    def nothing_for_the_first(messages):
        return AIMessage("Fine." if has_run(1, messages) else "")

    team.says(*[nothing_for_the_first] * 12)
    assert (await plan())["summary"] == "Completed 2 of 3 steps."
    assert told(plan, "step_error") == [{"type": "step_error", "step": 1, "content": NO_ANSWER}]
    assert NO_RESPONSE not in str(plan.events()) and NO_DEEP_RESPONSE not in str(team.model.seen)


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_one_that_was_cut_off_before_it_said_anything(plan, team, mode_of, mode):  # noqa: F811
    """As when the model has thought for too long."""
    mode_of(mode)

    def cut_off_at_first(messages):
        return ended("Fine.", "stop") if has_run(1, messages) else ended("")

    team.says(*[cut_off_at_first] * 12)
    await plan()
    assert [event["content"] for event in told(plan, "step_error")] == [CUT_OFF]


@pytest.mark.parametrize("last,why", [(ended(HALF), CUT_OFF), (ended(""), CUT_OFF), (AIMessage(""), NO_ANSWER)])
@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_one_that_goes_on_after_a_reviewer_is_judged_the_same(plan, team, answer, fake_db, mode, last, why):  # noqa: F811
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = mode

    def then(messages):
        return AIMessage("Noted.") if has_run(2, messages) else last

    three_steps(team, *[then] * 12)
    await plan()
    await answer()
    assert (await plan.go_on())[0]["summary"] == "Completed 2 of 3 steps."
    assert team.ran == [SEND]
    assert told(plan, "step_error") == [{"type": "step_error", "step": 2, "content": why}]
    assert (HALF in str(team.model.seen[-1])) is (HALF in last.content)


async def test_it_is_also_known_after_a_restart(plan, team, rows, work, fake_redis):  # noqa: F811
    """Then the end of the agent is read from its stream."""
    from app.features.agents import waiting_steps
    from app.features.approvals import approval_resume
    from app.features.approvals.approval_manager import resolve_approval

    three_steps(team, ended(HALF), "Noted.")
    await plan()
    [row] = rows("pending")
    await resolve_approval(row["id"], "approved", "00000000-0000-0000-0000-000000000001", None)
    await work()
    fake_redis.jobs[:] = [job for job in fake_redis.jobs if job.name != "run_deep_agent_resume"]
    await waiting_steps.after_answer(
        "a-1", row["thread_id"], approval_resume.run_id_of(row), row["id"], {"status": "already_finished"},
    )
    await plan.go_on()
    assert [event["content"] for event in told(plan, "step_error")] == [CUT_OFF]


CALLED = AIMessage("", tool_calls=[call("send_mail", "c1")], response_metadata={"finish_reason": "tool_calls"})
DONE = ToolMessage("sent", tool_call_id="c1")


@pytest.mark.parametrize("messages,why", [
    ([], ""),
    ([AIMessage("Done.")], ""),  # a model that does not say why it stopped
    ([ended("Done.", "stop")], ""),
    ([ended("Done.", "end_turn", "stop_reason")], ""),
    ([ended(HALF, "max_tokens", "stop_reason")], CUT_OFF),
    ([ended(HALF, "MAX_TOKENS")], CUT_OFF),
    ([ended(HALF), HumanMessage("Go on"), ended("Done.", "stop")], ""),
    ([ended("Done.", "stop"), ended(HALF)], CUT_OFF),
    ([CALLED, DONE, ended("", "stop")], NO_ANSWER),
    ([ended("I will send it.", "stop"), CALLED, DONE, ended("", "stop")], NO_ANSWER),
    ([ended(HALF), AIMessage("https://files.example/deck.pptx")], CUT_OFF),  # the app has added the link
    ([CALLED, DONE, ended("", "stop"), AIMessage("https://files.example/deck.pptx")], ""),
    ([ended("Done.", "stop"), note("[NEXT: look]")], ""),
    ([ended(HALF), note("[NEXT: look]")], CUT_OFF),
    ([AIMessage("", additional_kwargs={"images": ["data:"]})], ""),
    ([AIMessage(NO_DEEP_RESPONSE)], NO_ANSWER),
])
def test_why_an_answer_is_no_whole_one(messages, why):
    assert unfinished(messages) == why


@pytest.mark.parametrize("text,nothing", [("", True), (" \n", True), (NO_RESPONSE, True), (f"{NO_RESPONSE}, I fear", False)])
def test_what_is_no_answer(text, nothing):
    assert is_no_answer(text) is nothing


async def test_a_chat_is_told_too_and_still_gets_the_text(agents, team):
    from app.features.workflow import agent_tester

    team.says(ended(HALF))
    said = [event async for event in agent_tester.run_standalone_agent_stream("a-1", "go", requester_user_id="u")]
    assert HALF in said[-1]["response"] and said[-1]["unfinished"]
