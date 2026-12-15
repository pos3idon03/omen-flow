"""The text of an exception can hold a prompt, an address or a key: jobs and plans log its type only."""

import logging
from types import SimpleNamespace

import pytest

from app.dal import vector_dal
from app.features.agents import deep_agent_orchestrator
from app.features.channels import file_processor
from app.features.evaluation import evaluation_manager
from app.features.queue import worker
from app.features.queue.redis_pool import redis_manager
from app.features.queue.tasks import memory_consolidation_task
from app.features.workflow import agent_tester, memory_extractor, workflow_executor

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


async def test_what_people_say_is_not_logged_when_it_becomes_memories(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    async def model():
        return "vendor/embed"

    monkeypatch.setattr(memory_extractor, "memory_embedding_model", model)
    monkeypatch.setattr(memory_extractor, "_extract_memories_via_llm", fails)
    said = [{"role": "user", "content": "purple-elephant"}]
    assert await memory_extractor.extract_and_store_memories("w", "default", "t", said, []) == 0
    assert "ValueError" in caplog.text and "purple-elephant" not in caplog.text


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
    result = await deep_agent_orchestrator.execute_plan_to_stream("r1", plan, "conv-1", "u", "go")
    assert "ValueError" in caplog.text and "purple-elephant" not in caplog.text + str(result) + str(fake_redis.events("r1"))


async def fails_at_once(*args, **kwargs):
    await fails()
    yield ""


@pytest.mark.parametrize("what", ["evaluation", "memory extraction", "memories", "store", "attachment"])
async def test_what_goes_wrong_around_a_run(monkeypatch, caplog, what):
    """None of these stops the run, so the log is the only place that tells."""
    caplog.set_level(logging.DEBUG)
    do = workflow_executor
    if what == "evaluation":
        monkeypatch.setattr(evaluation_manager, "trigger_evaluation", fails)
        await do._dispatch_evaluation("t-1", "wf-1", None, [])
    elif what == "memory extraction":
        monkeypatch.setattr(redis_manager, "_arq_pool", SimpleNamespace(enqueue_job=fails))
        await do._dispatch_memory_extraction("wf-1", "t-1", [])
    elif what == "memories":
        monkeypatch.setattr(do, "retrieve_relevant_memories", fails)
        assert await do._retrieve_memories_safe("wf-1", "go") == ""
    elif what == "store":
        monkeypatch.setattr(vector_dal, "delete_embeddings_for_store", fails)
        await do._delete_store("s-1", None)
    else:
        monkeypatch.setattr(file_processor, "process_raw_attachment", fails)
        raw = [{"original_name": "purple-elephant.pdf", "file_type": "pdf"}]
        assert await do._ensure_attachments_processed(raw, "wf-1", "ann") == raw
    assert "ValueError" in caplog.text and "purple-elephant" not in caplog.text
