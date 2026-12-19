"""A stop says that an action may be partly done, whoever approved it: the reviewer, or the person in the conversation."""

import asyncio

import pytest

from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_a_stopped_run_never_acts import (
    MAIL, PARTLY, THREAD_ROUTES, approve, for_the_sender, press, starts_normally, typed,
)
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_plans_ask import plan, three_steps  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, job, reached


@pytest.mark.parametrize("route", ["run", *THREAD_ROUTES])
async def test_a_workflow(run, client, fake_redis, monkeypatch, route):
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    gate = run.before["act"] = Gate()
    task = asyncio.create_task(typed("resume"))
    await reached(gate)
    assert (await press(client, "/runs/r2/terminate" if route == "run" else THREAD_ROUTES[route].format("t-1")))[0]
    await ended(task)
    said = [m.content for m in (await run.state()).values["messages"] if PARTLY in m.content]
    assert len(said) == 1 and "send_mail" in said[0]
    last = fake_redis.events("r2")[-1]
    assert last["type"] == "terminated" and PARTLY in last["message"]
    run.before.clear()
    await starts_normally(run)


async def test_a_rejected_or_waiting_action_is_not_said_to_be_done(run, client, monkeypatch):
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    assert (await press(client, "/threads/t-1/terminate"))[0]
    assert not any(PARTLY in m.content for m in (await run.state()).values["messages"])


async def test_the_chat_of_an_agent(chat, team, client, fake_db):  # noqa: F811
    agent = fake_db.rows("standalone_agents")[0]
    agent["config"]["skill_approval_configs"]["mail"] = {"enabled": True, "notification_channel": "chat"}
    gate = team.during["send_mail"] = Gate()
    team.says(asks(call("send_mail", "c1", **MAIL)), "Sent.")
    await chat()
    shown = chat.events[-1]["interrupt_id"]
    task = asyncio.create_task(
        chat(path="/agents/a-1/chat/t-1/resume", decision="approved", interrupt_id=shown),
    )
    await reached(gate)
    assert (await press(client, "/threads/t-1/terminate"))[0]
    await asyncio.wait([task], timeout=5)
    last = fake_db.rows("agent_chat_history")[-1]
    assert last["role"] == "assistant" and PARTLY in last["content"] and "send_mail" in last["content"]


async def test_the_screen_of_a_plan(plan, team, rows, work, client):  # noqa: F811
    gate = team.during["send_mail"] = Gate()
    three_steps(team)
    await plan()
    await approve(rows()[0])
    task = asyncio.create_task(work())
    await reached(gate)
    assert (await press(client, "/deep-agent/runs/r1/terminate"))[0]
    await ended(task)
    last = plan.events()[-1]
    assert last["type"] == "terminated" and last["message"].startswith("Run was cancelled by user. ") and PARTLY in last["message"]
