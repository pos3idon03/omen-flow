"""The planning of a plan has an end in the activity log, also when nobody waits for it any more."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from app.features.agents import deep_agent_orchestrator
from app.features.workflow import run_event_stream, run_publisher


@pytest.fixture
def planner(fake_db, monkeypatch):
    """``planner.asked`` is set when the model is asked, ``planner.answer`` is what it says."""
    planner = SimpleNamespace(asked=asyncio.Event(), answer=None)

    async def ainvoke(messages):
        planner.asked.set()
        if planner.answer is None:
            await asyncio.Event().wait()
        return SimpleNamespace(content=planner.answer)

    async def model():
        return SimpleNamespace(ainvoke=ainvoke), {}

    async def agents(**kwargs):
        return [{"id": "a-1", "name": "Mailer"}]

    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", model)
    monkeypatch.setattr(deep_agent_orchestrator, "_build_agents_catalogue", agents)
    return planner


@pytest.fixture
def ends(fake_db):
    async def read():
        await asyncio.gather(*deep_agent_orchestrator._recording)
        rows = [row["event_type"] for row in fake_db.rows("logger_activity")]
        return [kind for kind in rows if kind not in ("workflow_started", "llm_response")]

    return read


async def listen():
    return [event async for event in deep_agent_orchestrator.make_plan("go", [], "u")]


async def test_a_planning_that_is_cut_off_while_it_thinks_leaves_an_end(planner, ends):
    listening = asyncio.create_task(listen())
    await planner.asked.wait()
    listening.cancel()
    await asyncio.gather(listening, return_exceptions=True)
    assert await ends() == ["workflow_terminated"]


async def test_one_that_is_cut_off_between_two_events_does_too(planner, ends):
    stream = deep_agent_orchestrator.make_plan("go", [], "u")
    await anext(stream)
    await stream.aclose()
    assert await ends() == ["workflow_terminated"]


async def test_a_plan_that_was_made_is_completed(planner, ends):
    planner.answer = '{"type": "plan", "steps": []}'
    assert (await listen())[-1] == {"type": "done"}
    assert await ends() == ["workflow_completed"]


async def test_what_the_model_said_is_not_in_the_log(planner, ends, caplog):
    planner.answer = "Dear Anna, your salary"
    await listen()
    assert "no JSON" in caplog.text and "salary" not in caplog.text


async def test_a_plan_whose_question_nobody_answers_is_not_kept_for_ever(fake_redis):
    """One that waits for a reviewer is: without its stream the answer would be refused."""
    expiry = fake_redis.redis.expiry
    await run_publisher.publish_event("r-1", {"type": "chunk", "content": "x"})
    assert expiry["run:r-1"] - time.time() > run_event_stream.BEGUN_TTL_SECONDS
    await run_publisher.publish_event("r-1", {"type": "step_clarification", "waits_for_reviewer": {"thread_id": "t"}})
    assert "run:r-1" not in expiry
    await run_publisher.publish_event("r-1", {"type": "execution_paused"})
    assert expiry["run:r-1"] - time.time() > run_event_stream.BEGUN_TTL_SECONDS
