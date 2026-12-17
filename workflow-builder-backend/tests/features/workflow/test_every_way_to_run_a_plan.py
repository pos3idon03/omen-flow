"""What the app, the conversation and the log get from a plan that the worker runs.

Like ``test_every_way_to_run``: ``every_way_to_run_a_plan.json`` was written by the code from before it shared one
loop with a stream that is gone now. Since then the waiting record has the step's ``tools``, what a step said stands
between two marks, and a step without any answer has failed. The agent is a script here. Plans whose agents really ask and act are in ``approvals/test_plans_ask.py``.
"""

import asyncio
import json
import re
from contextlib import contextmanager
from pathlib import Path

import pytest

from app.features.agents import deep_agent_orchestrator, waiting_steps
from app.features.workflow import agent_tester, pause_gate, run_event_stream
from app.utils.errors import WorkflowBuilderError
from tests.features.workflow import test_every_way_to_run as runs

GOLDEN = Path(__file__).with_name("every_way_to_run_a_plan.json")
PLAN = {"steps": [
    {"step_number": n, "agent_id": f"a-{n}", "agent_name": name, "description": f"do {n}", "expected_input": given}
    for n, name, given in ((1, "Ann", "look"), (2, "Bob", ""), (3, "Cleo", "note"))
]}
ASKS = "Before I go on I need more information.\n1. Which address should I send the mail to?\n2. What is the subject of it?"
LONG = "word " * 60
BROKEN = RuntimeError(runs.SECRET)
_MARK = re.compile(r"--- (begin|end) [0-9a-f]{8} ---")


def ends(text: str) -> list:
    return [{"type": "chunk", "content": text}, {"type": "done", "response": text}]


class PlanStory:
    """One plan, what its agents do, and everything that comes out."""

    def __init__(self, fake_db, fake_redis, monkeypatch) -> None:
        self.db, self.redis, self.patch = fake_db, fake_redis, monkeypatch
        self.agents: list[list] = []  # what the agent of each step sends, raises or waits at
        self.given: list[str] = []
        self.spans: list[str] = []
        self.told: list[str] = []
        fake_db.seed("deep_agent_conversations", {"id": "conv-1", "user_id": "u", "status": "planning"})
        monkeypatch.setattr(run_event_stream, "STOP_CHECK_SECONDS", 0.01)
        monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", self._agent)
        monkeypatch.setattr(deep_agent_orchestrator, "_get_tracer", lambda: self)
        monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", self._no_model)

    async def _no_model(self):
        raise RuntimeError(runs.SECRET)

    @contextmanager
    def start_as_current_span(self, name, attributes):
        self.spans.append(f"span {name} {json.dumps(attributes)}")
        yield

    async def _agent(self, **given):
        self.given.append(f"agent {json.dumps(given, sort_keys=True)}")
        for part in self.agents.pop(0):
            if isinstance(part, BaseException):
                raise part
            if isinstance(part, dict):
                yield f"data: {json.dumps(part)}\n\n"
            elif isinstance(part, str):
                yield part
            else:
                await part()

    async def go(self, agents: list[list], plan=None, answer: str | None = None, **more) -> None:
        self.agents = agents
        given = {"plan": plan or PLAN, "conversation_id": "conv-1", "user_id": "u", "original_intent": "Do it all", **more}
        if answer is not None:
            given |= {"resume_from_step": 2, "user_answer": answer}
        do = deep_agent_orchestrator
        try:
            run = do.execute_plan_to_stream if answer is None else do.resume_execute_to_stream
            self.told.append(f"result {json.dumps(await run(run_id='r1' if answer is None else 'r2', **given))}")
        except BaseException as exc:
            self.told.append(f"raised {type(exc).__name__} {exc}".replace(runs.SECRET, "<its text>"))
            if isinstance(exc, asyncio.CancelledError):
                raise

    async def outcome(self) -> list[str]:
        lines = list(self.told)
        for run_id in ("r1", "r2"):
            lines += [f"run:{run_id} {json.dumps(event)}" for event in self.redis.events(run_id)]
        for row in self.db.rows("logger_activity"):
            kept = {k: v for k, v in row.items() if v and k not in ("id", "created_at", "thread_id", "event_type", "source")}
            lines.append(f"log {row['event_type']} of {row['source']} on {row['thread_id']} {json.dumps(kept)}")
        for row in self.db.rows("deep_agent_messages"):
            kept = {k: row.get(k) for k in ("role", "message_type", "content", "metadata")}
            lines.append(f"message {json.dumps(kept)}")
        lines.append(f"conversation {self.db.rows('deep_agent_conversations')[0]['status']}")
        lines += self.given + self.spans
        lines.append(f"open step {await pause_gate.open_step('r1')}")
        lines.append(f"begun {await run_event_stream.begun_thread('r1')}")
        return [_MARK.sub(r"--- \1 <mark> ---", line) for line in runs.tidy(lines)]  # they are drawn each time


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
