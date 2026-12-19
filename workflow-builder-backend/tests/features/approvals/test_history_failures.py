"""The history of a conversation is for reading it again later: when it cannot be written, a run ends as it would have."""

import pytest

from app.dal import agent_chat_dal, deep_agent_conversation_dal
from app.features.queue import worker
from app.features.workflow import agent_tester
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_nobody_asked import down
from tests.features.approvals.test_plans_ask import NOTE, SEND, plan, three_steps  # noqa: F401


@pytest.fixture(params=["written", "not written"])
def history(request, monkeypatch):
    if request.param == "not written":
        monkeypatch.setattr(deep_agent_conversation_dal, "save_message", down)
        monkeypatch.setattr(agent_chat_dal, "save_message", down)


def events_of(fake_db) -> list[str]:
    return [r["event_type"] for r in fake_db.rows("logger_activity") if r["thread_id"] == "deep-agent-exec-conv-1"]


async def test_a_plan_is_completed(history, plan, team, answer, fake_db):  # noqa: F811
    three_steps(team)
    assert (await plan())["status"] == "waiting"
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed"
    assert team.ran == [SEND, NOTE] and plan.types().count("step_done") == 3 and "step_error" not in plan.types()
    assert plan.types()[-1] == "done" and plan.status() == "completed"
    assert events_of(fake_db)[-1] == "workflow_completed"


async def test_a_plan_is_stopped(history, plan, team, client, rows, fake_db):  # noqa: F811
    three_steps(team)
    await plan()
    await client.post("/deep-agent/runs/r1/terminate")
    assert plan.types()[-1] == "terminated" and plan.status() == "failed"
    assert [r["status"] for r in rows()] == ["superseded"] and events_of(fake_db)[-1] == "workflow_terminated"


async def test_a_plan_fails(history, plan, team, rows, fake_db, fake_redis):  # noqa: F811
    three_steps(team)
    await plan()
    fake_redis.redis.streams["run:r1"].clear()  # the worker died before it could tell that the plan waits
    args = ("r1", {"steps": []}, "conv-1", "u")
    assert await worker.run_deep_agent_execute({"job_try": 2}, *args) == {"status": "restarted"}
    assert plan.events() == [{"type": "error", "content": worker.RESTARTED_MESSAGE}] and plan.status() == "failed"
    assert [r["status"] for r in rows()] == ["superseded"] and events_of(fake_db)[-1] == "workflow_error"


async def test_an_agents_chat_is_answered(history, agents, team, rows):
    team.says(asks(call("create_note", "c1", text="hi")), "Noted.")
    said = [c async for c in agent_tester.run_standalone_agent_stream("a-1", "go", thread_id="t-1")]
    assert team.ran == [NOTE] and said[-1]["type"] == "done" and "Noted." in said[-1]["response"]
