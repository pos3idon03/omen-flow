"""An agent that goes on after an answer asks its model for the same one as before: a plan, a channel, or its own chat."""

import pytest

from app.features.workflow import agent_tester, pause_gate
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_extra_tools_of_a_step import NOTES, SENDS, plan  # noqa: F401


@pytest.fixture
def callers(fake_db):
    return lambda: [
        (row["source"], row["workflow_name"]) for row in fake_db.rows("logger_activity")
        if row["event_type"] == "llm_response" and row["node_name"] == "Mailer"
    ]


async def ask(team, thread="t-1", **names):
    """Until its question."""
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    return [event async for event in agent_tester.run_standalone_agent_stream("a-1", "go", thread, **names)]


async def test_a_step_of_a_plan_is_still_one_after_a_reviewer_answered(plan, team, callers, answer):  # noqa: F811
    team.says(SENDS, "Sent.")
    await plan([NOTES])
    await answer()
    await plan.go_on()
    assert len(callers()) == 2 and len(set(callers())) == 1 and callers()[0][0] == "deep_agent_orchestrator" and callers()[0][1]


async def test_a_channel_is_still_one_after_a_reviewer_answered(chat, team, callers, answer):  # noqa: F811
    await ask(team, source_override="channel_general_assistant")
    await answer()
    assert callers() == [("channel_general_assistant", "")] * 2


@pytest.mark.parametrize("saved", [True, False])
async def test_a_question_answered_in_the_chat_keeps_the_names(agents, team, callers, fake_db, monkeypatch, saved):
    """A run that waits since before the names were kept goes on too, as one of the agent's own chat."""
    fake_db.rows("standalone_agents")[0]["config"]["skill_approval_configs"]["mail"] = {"enabled": True, "notification_channel": "chat"}
    real = agent_tester._build_initial_state
    if not saved:
        monkeypatch.setattr(
            agent_tester, "_build_initial_state",
            lambda *args, **kwargs: {k: v for k, v in real(*args, **kwargs).items() if k != "calls_of"},
        )
    asked = (await ask(team, source_override="deep_agent_orchestrator", workflow_name_override="Deep Agent"))[-1]
    assert asked["type"] == "interrupt"
    before = callers()
    events = [event async for event in agent_tester.resume_standalone_agent_stream(
        "a-1", "t-1", "approved", app=pause_gate.AppAnswer(asked["interrupt_id"]),
    )]
    names = ("deep_agent_orchestrator", "Deep Agent") if saved else ("agent_testing", "")
    assert events[-1]["type"] == "done" and before == [names] and callers() == [names] * 2


async def test_the_next_message_on_a_thread_has_names_of_its_own(agents, team, callers):
    team.says("One.", "Two.")
    for names in ({"source_override": "channel_general_assistant"}, {}):
        _ = [event async for event in agent_tester.run_standalone_agent_stream("a-1", "go", "t-1", **names)]
    assert callers() == [("channel_general_assistant", ""), ("agent_testing", "")]
