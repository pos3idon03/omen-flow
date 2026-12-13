"""The text of an exception can hold a prompt, an address or a key: jobs and plans log its type only."""

import logging

import pytest

from app.features.agents import deep_agent_orchestrator
from app.features.evaluation import evaluation_manager
from app.features.queue import worker
from app.features.queue.tasks import memory_consolidation_task
from app.features.workflow import agent_tester, memory_extractor

TEXT = "purple-elephant at http://key@host"


async def fails(*args, **kwargs):
    raise ValueError(TEXT)


JOBS = {
    "evaluation": lambda: worker.run_evaluation({}, "e", None, "t", "w", []),
    "memories": lambda: worker.run_memory_extraction({}, "w", "t", [], []),
    "playground": lambda: worker.run_playground_memory_extraction({}, "tool", "t", []),
    "workflow": lambda: worker.run_memory_consolidation({}, "w", "default"),
    "tool": lambda: worker.run_tool_memory_consolidation({}, "tool", "default"),
}


@pytest.mark.parametrize("job", JOBS)
async def test_a_job_that_fails(monkeypatch, caplog, job):
    monkeypatch.setattr(evaluation_manager, "run_evaluation_inline", fails)
    monkeypatch.setattr(memory_extractor, "extract_and_store_memories", fails)
    monkeypatch.setattr(memory_consolidation_task, "consolidate_memories", fails)
    monkeypatch.setattr(memory_consolidation_task, "consolidate_tool_memories", fails)
    result = await JOBS[job]()
    assert result["status"] == "error" and "ValueError" in caplog.text
    assert "purple-elephant" not in caplog.text + str(result)


@pytest.mark.parametrize("broken", ["agent", "model", "plan"])
async def test_a_plan_that_fails(fake_db, fake_redis, monkeypatch, caplog, broken):
    caplog.set_level(logging.DEBUG)

    async def agent(**kwargs):
        if broken == "agent":
            await fails()
        yield 'data: {"type": "done", "response": "Done."}\n\n'

    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", agent)
    monkeypatch.setattr(deep_agent_orchestrator, "get_system_llm_config", fails)
    if broken == "plan":
        monkeypatch.setattr(deep_agent_orchestrator, "_run_step", fails_at_once)
    plan = {"steps": [{"step_number": 1, "agent_id": "a-1", "agent_name": "Mailer", "description": "send"}]}
    events = [e async for e in deep_agent_orchestrator.stream_execute(plan, "conv-1", "u", "go")]
    assert "ValueError" in caplog.text and "purple-elephant" not in caplog.text + "".join(events)


async def fails_at_once(*args, **kwargs):
    await fails()
    yield ""
