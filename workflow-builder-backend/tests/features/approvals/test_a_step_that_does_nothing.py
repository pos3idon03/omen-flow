"""A step of a plan is stopped when its agent does nothing for a while, however long it works while it does something."""

import asyncio
import logging

import pytest
from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk

from app.features.agents import deep_agent_orchestrator
from app.features.workflow import agent_tester, run_event_stream, thread_lock
from app.utils import config
from app.utils.llm_compat import invoke
from tests.features.approvals.agent_kit import ScriptedModel, asks, call
from tests.features.approvals.test_plans_ask import plan  # noqa: F401

CALL_IDLE = 0.4  # how long one call of the model may send nothing
IDLE = CALL_IDLE + 0.4  # how long a step may do nothing: a call that hangs is tried again before that
PAUSE = IDLE / 4  # well within it, however busy the machine is
NOTE = ("create_note", {"text": "hi"})


@pytest.fixture(autouse=True)
def short_idle(monkeypatch):
    monkeypatch.setattr(agent_tester, "_HEARTBEAT_INTERVAL_S", 0.01)
    monkeypatch.setattr(config, "get_llm_idle_seconds", lambda: CALL_IDLE)
    monkeypatch.setattr(deep_agent_orchestrator, "_ROOM_TO_TRY_AGAIN", IDLE - CALL_IDLE)
    monkeypatch.setattr(invoke, "_TRANSIENT_BASE_DELAY", 0.1)  # the wait before another try, which sends nothing


class Slow(ScriptedModel):
    """Says each answer word by word, ``PAUSE`` after the word before."""

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        words = self._generate(messages).generations[0].message.content.split(" ")
        for index, word in enumerate(words):
            await asyncio.sleep(PAUSE)
            yield ChatGenerationChunk(message=AIMessageChunk(content=f" {word}" if index else word))
        yield ChatGenerationChunk(message=AIMessageChunk(content="", response_metadata={"finish_reason": "stop"}))


class HangsOnce(ScriptedModel):
    """Sends nothing at all the first time it is asked, and its answer at once after that."""

    hung: list[bool] = []

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        if not self.hung:
            self.hung.append(True)
            await asyncio.sleep(IDLE * 20)
        yield ChatGenerationChunk(message=AIMessageChunk(content=self._generate(messages).generations[0].message.content))


async def test_a_step_that_does_nothing_is_stopped_and_the_plan_goes_on(plan, team):  # noqa: F811
    async def silent():
        await asyncio.sleep(IDLE * 20)

    team.during["create_note"] = silent
    team.says(asks(call("create_note", "c1", text="hi")), "Two.", "Three.")

    assert (await plan())["status"] == "completed"

    assert plan.types() == [
        "step_start", "tool_call", "step_error", "step_start", "step_done", "step_start", "step_done", "done",
    ]
    assert plan.events()[2]["content"] == f"Step stopped: no progress for {IDLE}s."


async def test_a_step_that_keeps_working_is_not_stopped(plan, team):  # noqa: F811
    async def short():
        await asyncio.sleep(PAUSE)

    team.during["create_note"] = short
    team.says(*[asks(call("create_note", f"c{n}", text="hi")) for n in range(4)], "Noted.", "Two.", "Three.")

    assert (await plan())["status"] == "completed"
    assert "step_error" not in plan.types() and team.ran == [NOTE] * 4


async def test_a_model_that_writes_slowly_is_not_stopped(plan, team):  # noqa: F811
    team.model = Slow(script=["Looked at it all.", "Two.", "Three."], seen=[])

    assert (await plan())["status"] == "completed"
    assert "step_error" not in plan.types() and plan.events()[1]["result"] == "Looked at it all."


async def test_stop_ends_a_step_that_does_nothing(plan, team, monkeypatch):  # noqa: F811
    """Stop is seen well before the step would be stopped for doing nothing."""
    for module in (run_event_stream, thread_lock):
        monkeypatch.setattr(module, "STOP_CHECK_SECONDS", 0.01)

    async def stopped():
        await run_event_stream.request_cancellation("r1")
        await asyncio.sleep(IDLE * 20)

    team.during["create_note"] = stopped
    team.says(asks(call("create_note", "c1", text="hi")), "Two.", "Three.")

    await plan()

    assert plan.types()[-1] == "terminated" and plan.status() == "failed"
    assert "step_error" not in plan.types()


async def test_a_call_that_hangs_is_tried_again_before_the_step_is_stopped(plan, team):  # noqa: F811
    team.model = HangsOnce(script=["Looked at it all.", "Two.", "Three."], seen=[], hung=[])

    assert (await plan())["status"] == "completed"
    assert "step_error" not in plan.types() and plan.events()[1]["result"] == "Looked at it all."


def test_a_step_may_do_nothing_longer_than_a_call(monkeypatch):
    monkeypatch.undo()  # the real limits
    monkeypatch.delenv("DEEP_AGENT_STEP_IDLE_SECONDS", raising=False)
    monkeypatch.delenv("LLM_IDLE_TIMEOUT_SECONDS", raising=False)

    assert deep_agent_orchestrator._step_idle_seconds() == 300 + 90


def test_a_shorter_limit_of_a_step_is_kept_but_logged(monkeypatch, caplog):
    monkeypatch.undo()  # the real limits
    monkeypatch.setenv("DEEP_AGENT_STEP_IDLE_SECONDS", "200")
    monkeypatch.delenv("LLM_IDLE_TIMEOUT_SECONDS", raising=False)
    caplog.set_level(logging.WARNING, logger="app")

    assert deep_agent_orchestrator._step_idle_seconds() == 200
    assert deep_agent_orchestrator._step_idle_seconds() == 200
    assert caplog.text.count("DEEP_AGENT_STEP_IDLE_SECONDS") == 1
