"""What the app, the conversation and the log get from a plan that the worker runs.

Like ``test_every_way_to_run``: ``every_way_to_run_a_plan.json`` was written by the code from before it shared one
loop with a stream that is gone now. Since then the waiting record has the step's ``tools``, what a step said stands
between two marks, and a step without any answer has failed. The agent is a script here. Plans whose agents really ask and act are in ``approvals/test_plans_ask.py``.
"""

import asyncio
import json
import re
from pathlib import Path

import pytest

from app.features.agents import deep_agent_orchestrator, waiting_steps
from app.features.workflow import run_event_stream
from app.utils.errors import WorkflowBuilderError
from tests.features.agents.plan_story import PLAN, PlanStory, ends
from tests.features.workflow import test_every_way_to_run as runs

GOLDEN = Path(__file__).with_name("every_way_to_run_a_plan.json")
ASKS = "Before I go on I need more information.\n1. Which address should I send the mail to?\n2. What is the subject of it?"
LONG = "word " * 60
BROKEN = RuntimeError(runs.SECRET)


@pytest.fixture
def story(fake_db, fake_redis, monkeypatch):
    return PlanStory(fake_db, fake_redis, monkeypatch)


CALLS = [
    ": keepalive\n\n", "data: not json\n\n", {"type": "thread_id", "thread_id": "t-9"},
    {"type": "thinking", "content": "hm"}, {"type": "tool_call", "name": "search"},
    {"type": "tool_result", "name": "search", "content": "found"}, {"type": "tool_call"}, *ends("Found it."),
]
DONE = ends("Done.")
IDLE = {"type": "terminated", "reason": "idle"}
AGENTS = {
    "all done": [CALLS, ends("Sent."), ends("Noted.")],
    "only the end says it": [[{"type": "done", "response": "At the end."}], DONE, DONE],
    "only thoughts": [[{"type": "thinking", "content": "I thought "}, {"type": "thinking", "content": "so."}], DONE, DONE],
    "says nothing": [[], DONE, DONE],
    "agent error": [[{"type": "chunk", "content": "Half"}, {"type": "error", "message": "Its own words."}], DONE, DONE],
    "agent error without words": [[{"type": "error"}], DONE, DONE],
    "agent raises": [[{"type": "chunk", "content": "Half"}, BROKEN], DONE, DONE],
    "agent raises a sentence": [[WorkflowBuilderError(runs.SENTENCE)], DONE, DONE],
    "too long, with much": [[{"type": "chunk", "content": LONG}, IDLE], DONE, DONE],
    "too long, with little": [[{"type": "thinking", "content": "Half"}, IDLE], DONE, DONE],
    "too long, with nothing": [[IDLE], DONE, DONE],
    "only says what it will do": [ends("I will now send the mail."), DONE, DONE],
    "asks the user": [DONE, ends(ASKS)],
    "every step fails": [[BROKEN], [BROKEN], [BROKEN]],
}


@pytest.mark.parametrize("name", AGENTS)
async def test_a_plan(story, name):
    await story.go([list(step) for step in AGENTS[name]])
    agree(f"{name}, worker", await story.outcome())


@pytest.mark.parametrize("name", [
    "agent error", "agent error without words", "agent raises", "agent raises a sentence", "too long, with little",
    "too long, with nothing", "only says what it will do", "says nothing",
])
async def test_a_step_that_failed_is_a_failed_step(story, name):
    await story.go([list(step) for step in AGENTS[name]])

    told = [event for event in story.redis.events("r1") if event.get("step") == 1]
    assert [event["type"] for event in told if event["type"] != "step_start"] == ["step_error"]
    why = told[-1]["content"]
    saved = story.db.rows("deep_agent_messages")[0]  # what the app shows after a reload is what it showed before
    assert (saved["role"], saved["message_type"], saved["content"]) == ("system", "step_result", f"Step 1 error: {why}")
    assert saved["metadata"]["error"] is True
    ours, _, partial = why.partition(" Partial output: ")  # what its agent said is told apart from our own words
    assert f"Step 1 (Ann) failed: {ours}" in _told(story, 1)
    assert not partial or re.search(rf"--- begin (\w+) ---\n{partial}\n--- end \1 ---", _told(story, 1))
    done = story.redis.events("r1")[-1]
    assert (done["summary"], done["completed_count"]) == ("Completed 2 of 3 steps.", 2)


def _told(story, index: int) -> str:
    """The message that the agent of this step was given."""
    return json.loads(story.given[index].removeprefix("agent "))["message"]


async def test_a_plan_without_steps(story):
    await story.go([], {"steps": []})
    agree("no steps, worker", await story.outcome())


async def test_no_steps_left(story):
    await story.go([], start_from_step=9, origin="orbit", prior_context="Before.")
    agree("no steps left, worker", await story.outcome())


@pytest.mark.parametrize("error", [BROKEN, WorkflowBuilderError(runs.SENTENCE)])
async def test_the_plan_itself_fails(story, monkeypatch, error):
    async def fail(*args):
        raise error

    monkeypatch.setattr(deep_agent_orchestrator, "_detect_step_clarification", fail)
    await story.go([DONE])
    agree(f"plan fails with {type(error).__name__}, worker", await story.outcome())


async def test_the_users_answer(story):
    await story.go([DONE, ends(ASKS)])
    await story.go([ends("Sent."), ends("Noted.")], answer="to a@example.com", prior_context="Looked.")
    agree("user answers, worker", await story.outcome())


async def test_an_answer_to_a_stopped_plan(story):
    await story.go([DONE, ends(ASKS)])
    await run_event_stream.request_cancellation("r1")
    await waiting_steps.stop_if_paused("r1")
    await story.go([], answer="to a@example.com")
    agree("answer to a stopped plan, worker", await story.outcome())


async def test_an_answer_that_cannot_be_checked(story, monkeypatch):
    async def fail(*args):
        raise BROKEN

    monkeypatch.setattr(waiting_steps, "take_pause", fail)
    with pytest.raises(RuntimeError):  # its job deals with it
        await deep_agent_orchestrator.resume_execute_to_stream("r2", PLAN, "conv-1", "u", "", 2, "yes")


async def test_after_a_reviewers_answer(story):
    """The first step was done before this: only its result is told."""
    await story.go([ends("Noted.")], answer="", step_response="Sent.", completed_before=1, begun_id="job-1")
    agree("step was done, worker", await story.outcome())


@pytest.mark.parametrize("asked", [
    {"type": "interrupt", "notification_channel": "chat", "agent_id": "a-1", "thread_id": "t-9"},
    {"type": "interrupt", "notification_channel": "approvals_page", "agent_id": "a-1", "thread_id": "t-9"},
    {"type": "interrupt", "notification_channel": "approvals_page", "agent_id": "a-1", "thread_id": "t-9", "resume_run_id": "r9"},
    {"type": "error", "message": "Not known.", "may_wait": True},
], ids=["sender", "nobody asked", "reviewer", "not known"])
async def test_a_step_that_asks(story, asked, request):
    await story.go([[asked], DONE, DONE])
    agree(f"asks worker-{request.node.callspec.id}", await story.outcome())


@pytest.mark.parametrize("when", ["before", "during", "at the question", "shutdown"])
async def test_a_worker_that_is_stopped(story, when):
    async def stop():
        await run_event_stream.request_cancellation("r1")
        await asyncio.sleep(5 if when == "during" else 0)

    async def killed():
        task.cancel()
        await asyncio.sleep(5)

    if when == "before":
        await stop()
    step = {"during": [stop], "at the question": [stop, *ends(ASKS)], "shutdown": [killed]}.get(when, DONE)
    task = asyncio.create_task(story.go([step, DONE, DONE]))
    await asyncio.wait({task}, timeout=4)
    assert task.done()
    agree(f"stopped {when}, worker", await story.outcome())


@pytest.mark.parametrize("kind", ["step_start", "tool_call", "step_done", "step_clarification", "execution_paused", "done"])
async def test_a_worker_that_cannot_tell_an_event(story, monkeypatch, kind):
    """Redis fails once, for the first event of this kind."""
    real, failed = run_event_stream.publish_event, []

    async def publish(run_id, event):
        if event["type"] == kind and not failed:
            failed.append(1)
            raise BROKEN
        return await real(run_id, event)

    monkeypatch.setattr(run_event_stream, "publish_event", publish)
    await story.go([CALLS, ends(ASKS) if kind in ("step_clarification", "execution_paused") else DONE, DONE])
    assert failed
    agree(f"cannot tell {kind}, worker", await story.outcome())


def agree(case: str, lines: list[str]) -> None:
    runs.agree(case, lines, GOLDEN)


async def test_a_step_whose_run_was_stopped_stops_the_plan_and_did_not_go_idle(story):
    stopped = {"type": "terminated", "reason": "stopped", "message": "This was stopped."}
    await story.go([[{"type": "chunk", "content": "Half"}, stopped], DONE, DONE])

    told = story.redis.events("r1")
    assert "no progress" not in json.dumps(told) and "step_error" not in [event["type"] for event in told]
    assert told[-1]["type"] == "terminated" and len(story.given) == 1
