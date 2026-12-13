"""An answer that comes too late is refused with a code, next to the sentence, wherever it was given."""

import json

import pytest

from app.dtos.deep_agent_orchestrator_dto import ResumeDeepAgentRunRequest
from app.features.agents import waiting_steps
from app.features.approvals import approval_manager
from app.features.workflow import pause_gate, reviewer_questions, workflow_executor
from app.features.workflow.run_event_stream import request_cancellation
from app.utils import errors
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_a_stopped_run_never_acts import for_the_sender, run_job, send
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_plans_ask import PLAN, plan  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND
from tests.features.approvals.test_stop_and_shutdown import job
from tests.features.approvals.test_stop_ends_the_question import approve

CODE = "no_question_waiting"
BODY = {"workflow_id": "wf-1", "thread_id": "t-1", "message": "approved", "input": "approved"}
PLAN_ANSWER = {
    "plan": PLAN, "conversation_id": "conv-1", "original_intent": "x", "resume_from_step": 1, "user_answer": "yes",
}


def is_gone(response) -> bool:
    body = response.json()
    assert response.status_code == 409 and isinstance(body["detail"], str) and body["detail"]
    return body.get("code") == CODE


def last_event(response) -> dict:
    return [json.loads(x[6:]) for x in response.text.splitlines() if x.startswith("data: ")][-1]


def test_which_refusals_mean_it():
    gone = [
        errors.NoQuestionError(), errors.QuestionStoppedError(), errors.QuestionClosedError(),
        errors.ApprovalOutOfDateError("why"), errors.ApprovedToolGoneError(),
        approval_manager.ApprovalAlreadyResolvedError({"status": "approved"}),
    ]
    other = [
        errors.ThreadBusyError(), errors.QuestionNotReadError(),
        errors.RunLockUnavailableError(), errors.QuestionUnknownError(), approval_manager.ApprovalNotQueuedError(),
        approval_manager.ApprovalNotAllowedError(), approval_manager.ApprovalNotFoundError("a"), ValueError("x"),
    ]
    assert [errors.code_of(e) for e in gone] == [{"code": CODE}] * len(gone)
    assert [errors.code_of(e) for e in other] == [{}] * len(other)
    assert errors.code_of(errors.ReviewerRequiredError()) == {"code": "waiting_for_reviewer"}


@pytest.mark.parametrize("why", ["answered", "out of date", "stopped"])
async def test_an_approval(run, rows, client, why):
    run.plan = [SEND]
    await job()
    if why == "answered":
        await approve(rows()[0])
    elif why == "stopped":
        await client.post("/runs/r1/terminate")
    else:
        await pause_gate.end_questions("t-1")
    for _ in range(2):
        assert is_gone(await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"}))


@pytest.mark.parametrize("path", ["/threads/t-1/resume", "/runs/resume"])
async def test_an_answer_to_nothing(run, client, path):
    await job()
    assert is_gone(await client.post(path, json=BODY))


async def test_an_answer_to_nothing_on_a_stream(run, client):
    await job()
    for path in ("/threads/t-1/resume/stream", "/chat/threads/t-1/resume/stream"):
        last = last_event(await client.post(path, json=BODY))
        assert (last["type"], last["code"]) == ("error", CODE) and last["message"]


async def test_the_buttons_of_an_agents_chat(chat, team):  # noqa: F811
    team.says("Hello.")
    await chat()
    await chat(path="/agents/a-1/chat/t-1/resume", decision="approved")
    assert chat.events[-1]["code"] == CODE


@pytest.mark.parametrize("path", ["/workflows/wf-1/execute", "/threads/t-1/resume", "/runs/start", "/runs/resume", "/chat/route"])
async def test_a_question_that_was_ended_because_nobody_can_be_asked(run, client, monkeypatch, path):
    async def ended(thread_id):
        return True

    async def routed(**kwargs):
        return await workflow_executor.execute_workflow("wf-1", "x", thread_id="t-1")

    run.plan = [SEND]
    await job()
    monkeypatch.setattr(reviewer_questions, "repair_question", ended)
    monkeypatch.setattr("app.features.workflow.chat_router.route_and_execute", routed)
    assert is_gone(await client.post(path, json=BODY))


async def test_a_plan_that_was_stopped_while_it_asked(plan, client):  # noqa: F811
    as_sent = ResumeDeepAgentRunRequest(**PLAN_ANSWER).plan.model_dump()
    await waiting_steps.begin_pause("r1", as_sent, "conv-1", "u", None, 1)
    await pause_gate.set_plan_run("r1", stopped=True)
    assert is_gone(await client.post("/deep-agent/runs/resume", json=PLAN_ANSWER))
    response = await client.post("/deep-agent/execute/resume/stream", json=PLAN_ANSWER)
    refused = json.loads(response.text.split("data: ")[1])
    assert (refused["type"], refused["code"]) == ("error", CODE) and refused["content"]


async def test_the_run_of_a_queued_answer(run, client, fake_redis, monkeypatch):
    """The question ends after the answer was accepted, so the answer's own run says it."""
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()
    run_id = await send(client, "resume")
    await request_cancellation("r1")
    assert (await run_job(fake_redis))["status"] == "error"
    assert fake_redis.events(run_id)[-1]["code"] == CODE


async def test_other_refusals_do_not_have_this_code(run, client):
    run.plan = [SEND]
    await job()
    for path in ("/threads/t-1/resume", "/runs/resume", "/runs/start"):
        response = await client.post(path, json=BODY)
        assert response.status_code == 409 and response.json() == {
            "detail": "This is waiting for a reviewer's approval. It will continue once they answer.",
            "code": "waiting_for_reviewer",
        }
    missing = await client.post("/approvals/00000000-0000-0000-0000-000000000009/resolve", json={"decision": "approved"})
    assert missing.status_code == 404 and "code" not in missing.json()
