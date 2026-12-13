"""A resume interrupted by a worker shutdown is recorded, never run a second time."""

import pytest

from app.features.agents import deep_agent_orchestrator
from app.features.queue import worker
from app.features.workflow import workflow_executor
from app.features.workflow.run_event_stream import mark_begun

RESUME = ("run-1", "wf-1", "t-1", "approved", None, "user-7")
PLAN = {"steps": [{"step_number": 1, "agent_name": "A"}, {"step_number": 2, "agent_name": "B"}]}
DEEP = ("run-2", PLAN, "conv-1", "user-7", "intent", 2, "my secret answer", "", None)


@pytest.fixture
def ran(monkeypatch):
    calls: list[str] = []

    async def resume(**kwargs):
        calls.append(kwargs["run_id"])
        return {"status": "completed"}

    monkeypatch.setattr(workflow_executor, "resume_workflow_to_stream", resume)
    monkeypatch.setattr(deep_agent_orchestrator, "resume_execute_to_stream", resume)
    return calls


async def test_a_retried_resume_is_recorded_as_failed_and_not_run(fake_db, fake_redis, ran):
    fake_db.seed("workflows", {"id": "wf-1", "name": "Invoices"})
    result = await worker.run_user_resume({"job_try": 2}, *RESUME)
    assert result == {"status": "restarted"} and ran == []
    assert fake_redis.events("run-1") == [{"type": "error", "message": worker.RESTARTED_MESSAGE}]
    assert fake_redis.redis.expiry["run:run-1"]
    [event] = fake_db.rows("logger_activity")
    assert (event["event_type"], event["workflow_id"], event["thread_id"]) == ("workflow_error", "wf-1", "t-1")
    assert event["workflow_name"] == "Invoices" and event["finished_at"]


async def test_the_app_is_told_even_when_the_workflow_is_gone(fake_db, fake_redis, ran):
    await worker.run_user_resume({"job_try": 2}, *RESUME)
    assert fake_redis.events("run-1")[0]["type"] == "error"
    assert fake_db.rows("logger_activity")[0]["event_type"] == "workflow_error"


async def test_a_first_resume_runs(fake_db, fake_redis, ran):
    await worker.run_user_resume({"job_try": 1}, *RESUME)
    await worker.run_deep_agent_resume({"job_try": 1}, *DEEP)
    assert ran == ["run-1", "run-2"]
    assert fake_db.rows("logger_activity") == []


async def test_a_deep_agent_resume_that_had_begun_is_recorded_as_failed_and_not_run(fake_db, fake_redis, ran, caplog):
    await mark_begun("run-2", "deep-agent-exec-conv-1")
    fake_db.seed("deep_agent_conversations", {"id": "conv-1", "user_id": "user-7", "status": "executing"})
    result = await worker.run_deep_agent_resume({"job_try": 2}, *DEEP)
    assert result == {"status": "restarted"} and ran == []
    assert fake_redis.events("run-2") == [{"type": "error", "content": worker.RESTARTED_MESSAGE}]
    [message] = fake_db.rows("deep_agent_messages")
    assert worker.RESTARTED_MESSAGE in message["content"] and message["metadata"] == {"error": True, "run_id": "run-2"}
    assert message["message_type"] == "execution_done"
    assert fake_db.rows("deep_agent_conversations")[0]["status"] == "failed"
    assert [e["event_type"] for e in fake_db.rows("logger_activity")] == ["workflow_error"]
    assert "my secret answer" not in caplog.text


async def test_a_failed_resume_logs_the_error_type_only(fake_db, fake_redis, monkeypatch, caplog):
    async def boom(**kwargs):
        raise RuntimeError("purple elephant")

    monkeypatch.setattr(workflow_executor, "resume_workflow_to_stream", boom)
    monkeypatch.setattr(deep_agent_orchestrator, "resume_execute_to_stream", boom)
    await worker.run_user_resume({"job_try": 1}, *RESUME)
    await worker.run_deep_agent_resume({"job_try": 1}, *DEEP)
    assert "purple elephant" not in caplog.text and "RuntimeError" in caplog.text


async def test_a_deep_agent_resume_that_had_not_begun_runs_on_a_retry(fake_db, fake_redis, ran):
    assert (await worker.run_deep_agent_resume({"job_try": 2}, *DEEP))["status"] == "completed"
    assert ran == ["run-2"] and fake_redis.events("run-2") == []


async def test_first_runs_from_the_app_still_run_on_a_retry(monkeypatch, fake_redis):
    calls = []

    async def execute(**kwargs):
        calls.append(kwargs["run_id"])
        return {"status": "completed"}

    monkeypatch.setattr(workflow_executor, "execute_workflow_to_stream", execute)
    await worker.run_user_workflow({"job_try": 2}, "run-3", "wf-1", "hello")
    assert calls == ["run-3"]
