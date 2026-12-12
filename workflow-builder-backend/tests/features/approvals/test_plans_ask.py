"""A step of a plan that needs a reviewer stops the plan, and the answer lets it go on."""

import asyncio

import pytest
from arq import Retry

from app.features.agents import deep_agent_orchestrator, waiting_steps
from app.features.approvals import approval_resume
from app.features.queue import worker
from app.features.workflow import agent_tester
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached, shut_down

SEND = ("send_mail", {"to": "a@example.com"})
NOTE = ("create_note", {"text": "hi"})
WAITING = "step_clarification"  # shown as a message; without "execution_paused" the app lets nobody type an answer
WAITS = "This step is waiting for a reviewer's approval. It will continue once they answer."
OUT_OF_DATE = "This request is out of date, so nothing was approved."
PLAN = {"steps": [
    {"step_number": n, "agent_id": "a-1", "agent_name": "Mailer", "description": text, "expected_input": text}
    for n, text in ((1, "Look"), (2, "Send"), (3, "Note"))
]}


@pytest.fixture
def plan(agents, team, fake_db, fake_redis, slack, slack_channel, monkeypatch):
    """Start the plan, and run the jobs that go on with it, as the worker does. ``plan.types()`` is what the app got."""
    fake_db.seed("deep_agent_conversations", {"id": "conv-1", "user_id": "u", "status": "planning"})

    async def no_model():
        raise RuntimeError("none")

    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", no_model)
    done: list[str] = []

    async def start():
        return await worker.run_deep_agent_execute({}, "r1", PLAN, "conv-1", "u", "Do it all")

    async def go_on():
        jobs = [j for j in fake_redis.jobs if j.name == "run_deep_agent_resume" and j.job_id not in done]
        done.extend(j.job_id for j in jobs)
        return [await worker.run_deep_agent_resume({}, *j.args, **j.kwargs) for j in jobs]

    start.go_on = go_on
    start.events = lambda: fake_redis.events("r1")
    start.types = lambda: [e["type"] for e in start.events()]
    start.status = lambda: fake_db.rows("deep_agent_conversations")[0]["status"]
    return start


def three_steps(team, *after_the_answer):
    team.says(
        "Looked.", asks(call("send_mail", "c1", to="a@example.com")),
        *(after_the_answer or ("Mail sent.", asks(call("create_note", "c2", text="hi")), "Noted.")),
    )


async def test_a_guarded_step_stops_the_plan_and_says_why(plan, team, rows, slack):
    three_steps(team)
    assert (await plan())["status"] == "waiting" and team.ran == []
    assert plan.types() == ["step_start", "step_done", "step_start", WAITING]
    last = plan.events()[-1]
    assert last["message"] == WAITS and last["questions"] == [] and last["step"] == 2
    [row] = rows()
    assert (row["workflow_id"], row["metadata"]["target_type"], row["status"]) == ("a-1", "agent", "pending")
    assert len(slack.sent) == 1 and plan.status() == "executing"


@pytest.mark.parametrize("decision,ran", [("approved", [SEND, NOTE]), ("rejected", [NOTE])])
async def test_the_answer_ends_the_step_and_the_plan_goes_on(plan, team, answer, decision, ran):
    three_steps(team)
    await plan()
    await answer(decision)
    assert (await plan.go_on())[0]["status"] == "completed"
    assert team.ran == ran and plan.status() == "completed"
    assert plan.types() == [
        "step_start", "step_done", "step_start", WAITING, "step_done", "step_start", "tool_call", "tool_result",
        "step_done", "done",
    ]
    sent, end = plan.events()[4], plan.events()[-1]
    assert (sent["step"], sent["result"]) == (2, "Mail sent.") and end["summary"] == "All 3 steps completed."
    last_task = team.model.seen[-1]
    assert any("Looked." in str(m.content) and "Mail sent." in str(m.content) for m in last_task)


async def test_a_second_guarded_call_keeps_the_plan_waiting(plan, team, rows, answer):
    three_steps(team, asks(call("send_mail", "c2", to="a@example.com")), "Mail sent.", "Noted.")
    await plan()
    await answer()
    assert team.ran == [SEND] and len(rows("pending")) == 1 and await plan.go_on() == []
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed" and team.ran == [SEND, SEND]


async def test_a_deep_agents_step_waits_too(plan, team, fake_db, answer):
    fake_db.rows("standalone_agents")[0]["config"]["execution_mode"] = "deep_agent"
    three_steps(team)
    assert (await plan())["status"] == "waiting" and team.ran == []
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed" and team.ran == [SEND, NOTE]


async def test_stop_while_it_waits_ends_the_plan_and_the_question(plan, team, rows, client, slack, slack_channel, work):
    three_steps(team)
    await plan()
    assert (await client.post("/deep-agent/runs/r1/terminate")).json()["terminated"]
    assert plan.types()[-1] == "terminated" and plan.status() == "failed"
    [row] = rows()
    assert row["status"] == "superseded"
    await slack.click(slack_channel, f"{row['id']}|approved")
    assert await work() == [] and team.ran == []


async def test_stop_while_the_approved_action_runs_asks_nobody_again(plan, team, rows, client, work):
    gate = team.during["send_mail"] = Gate()
    three_steps(team)
    await plan()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    task = asyncio.create_task(work())
    await reached(gate)
    await client.post("/deep-agent/runs/r1/terminate")
    await ended(task)
    assert plan.types()[-1] == "terminated" and rows("pending") == [] and await plan.go_on() == []


async def test_an_answer_after_the_plan_has_ended_does_nothing(plan, team, rows, client, work, fake_db):
    """For example when the same conversation has finished another plan since."""
    three_steps(team)
    await plan()
    fake_db.rows("deep_agent_conversations")[0]["status"] = "completed"
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert (await work())[0]["status"] == "out_of_date" and team.ran == []
    assert [r["status"] for r in rows()] == ["superseded"] and "error" not in plan.types()


async def test_a_deleted_agent_ends_the_plan(plan, team, rows, client, work, fake_db):
    three_steps(team)
    await plan()
    fake_db.tables["standalone_agents"].clear()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert (await work())[0]["status"] == "out_of_date"
    assert plan.events()[-1] == {"type": "error", "content": OUT_OF_DATE} and plan.status() == "failed"


async def test_a_restart_during_the_action_keeps_the_plan_waiting(plan, team, rows, client, work, answer):
    gate = team.during["send_mail"] = Gate()
    three_steps(team)
    await plan()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    task = asyncio.create_task(work())
    await reached(gate)
    await shut_down(task)
    await work(job_try=2, again=True)
    assert plan.types()[-1] == WAITING and len(rows("pending")) == 1
    team.during.clear()
    await answer()
    assert (await plan.go_on())[0]["status"] == "completed"


async def test_a_failure_to_continue_the_plan_is_tried_again(plan, team, rows, client, work, monkeypatch):
    three_steps(team)
    await plan()
    monkeypatch.setattr(waiting_steps, "step_of", broken := _Broken(waiting_steps.step_of))
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    broken.after = 1  # the agent's own run still reads it
    with pytest.raises(Retry):
        await work()
    broken.after = None
    await work(job_try=2, again=True)
    assert [r["status"] for r in await plan.go_on()] == ["completed"] and team.ran == [SEND, NOTE]


class _Broken:
    """``real``, which fails once it was called ``after`` times."""

    def __init__(self, real):
        self.real, self.after = real, None

    async def __call__(self, *args):
        if self.after == 0:
            raise ConnectionError("down")
        if self.after:
            self.after -= 1
        return await self.real(*args)


async def test_a_restart_after_the_step_ended_still_goes_on_once(plan, team, rows, client, work, monkeypatch):
    three_steps(team)
    await plan()
    real = worker.after_answer

    async def lost(*args, **kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(worker, "after_answer", lost)
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    with pytest.raises(asyncio.CancelledError):
        await work()
    monkeypatch.setattr(worker, "after_answer", real)
    await work(job_try=2, again=True)
    await work(job_try=2, again=True)
    assert [r["status"] for r in await plan.go_on()] == ["completed"] and team.ran == [SEND, NOTE]


@pytest.mark.parametrize("after_the_action", [False, True])
async def test_a_step_that_fails(plan, team, rows, answer, monkeypatch, after_the_action):
    """Before the action the reviewer is asked again. After it nothing can be asked, so the plan fails."""
    three_steps(team)
    await plan()
    real = agent_tester._agent_events

    async def fails(*args, **kwargs):
        if after_the_action:
            async for event in real(*args, **kwargs):
                if event["type"] == "done":
                    break
                yield event
        raise RuntimeError("purple elephant")
        yield

    monkeypatch.setattr(agent_tester, "_agent_events", fails)
    await answer()
    if after_the_action:
        assert plan.types()[-1] == "error" and plan.status() == "failed" and rows("pending") == []
    else:
        assert plan.types()[-1] == WAITING and len(rows("pending")) == 1 and team.ran == []


async def test_a_question_only_the_chat_could_answer_fails_the_plan(plan, team, rows, fake_db):
    for guard in fake_db.rows("standalone_agents")[0]["config"]["skill_approval_configs"].values():
        guard["notification_channel"] = "chat"
    three_steps(team)
    assert (await plan())["status"] == "error" and team.ran == [] and rows() == []
    assert "own chat" in plan.events()[-1]["content"] and plan.status() == "failed"


async def test_a_plan_without_a_run_refuses_guarded_tools(plan, team, rows, client):
    """The older stream ends with the request, so nothing could go on after an answer."""
    team.says("Looked.", asks(call("send_mail", "c1", to="a@example.com")), "I could not send it.", "Noted.")
    body = {"plan": {"type": "plan", "reasoning": "", **PLAN}, "conversation_id": "conv-1", "original_intent": "go"}
    response = await client.post("/deep-agent/execute/stream", json=body)
    assert response.status_code == 200 and team.ran == [] and rows() == []
    assert "cannot wait" in str(team.model.seen) and '"type": "done"' in response.text


def test_the_jobs_text_is_hidden():
    assert ":run_deep_agent_resume" in worker._HideTriggerArguments._JOBS


async def test_the_lost_job_sweep_goes_on_with_the_plan(plan, team, rows, client, work, fake_redis, fake_db):
    three_steps(team)
    await plan()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    fake_redis.jobs.clear()
    now = approval_resume.datetime.now(approval_resume.timezone.utc)
    fake_db.rows("approvals")[0]["resolved_at"] = (now - approval_resume.REQUEUE_AFTER * 2).isoformat()
    fake_db.rows("approvals")[0]["metadata"].pop("resume_queued_at")
    assert await approval_resume.requeue_lost_resumes() == 1
    await work()
    assert (await plan.go_on())[0]["status"] == "completed" and team.ran == [SEND, NOTE]
