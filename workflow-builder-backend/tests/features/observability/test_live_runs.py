"""Live Runs shows each thread once, as its newest record says, however much the activity log holds."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import approval_dal, logger_activity_dal
from app.features.observability import activity_manager
from app.features.workflow import workflow_executor
from app.utils.errors import RunStoppedError
from tests.fakes import FakeQuery
from tests.features.approvals.conftest import run  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached

NOW = datetime.now(UTC)


def record(thread_id, event_type, minutes_ago, **more):
    at = (NOW - timedelta(minutes=minutes_ago)).isoformat()
    return {"thread_id": thread_id, "event_type": event_type, "workflow_id": "wf-1", "workflow_name": "Mailer",
            "created_at": at, "started_at": at, "node_name": "", **more}


async def shown():
    return {item.thread_id: item for item in (await activity_manager.get_live_runs()).data}


async def test_all_runs_are_there_above_a_thousand_records(fake_db):
    """The newest ones too, which the cap of PostgREST used to cut off."""
    for n in range(1100):
        fake_db.seed("logger_activity", record(f"done-{n}", "workflow_started", 60), record(f"done-{n}", "workflow_completed", 59))
    fake_db.seed("logger_activity", *(record(f"old-{n}", "workflow_started", 90) for n in range(1100)))
    fake_db.seed("logger_activity", record("new", "workflow_started", 1))
    runs = await shown()
    assert "new" in runs and len(runs) == 1101


async def test_a_thread_is_what_its_newest_record_says(fake_db):
    fake_db.seed(
        "logger_activity",
        record("t-1", "workflow_started", 60), record("t-1", "workflow_completed", 50), record("t-1", "workflow_started", 5),
        record("t-2", "workflow_started", 60), record("t-2", "workflow_interrupted", 50),
        record("t-3", "workflow_started", 60), record("t-3", "workflow_error", 50, error_payload={"reason": "step_limit"}),
        record("t-4", "workflow_started", 60), record("t-4", "workflow_terminated", 50),
        record("t-5", "workflow_interrupted", 50),
        record("t-1", "node_started", 55, node_name="earlier"), record("t-1", "node_started", 4, node_name="writer"),
    )
    fake_db.seed("approvals", {"thread_id": "t-2", "status": "pending"})
    runs = await shown()
    assert {thread: item.status for thread, item in runs.items()} == {
        "t-1": "running", "t-2": "to_be_approved", "t-3": "error", "t-5": "interrupted",
    }
    assert runs["t-1"].started_at == NOW - timedelta(minutes=5) and runs["t-1"].current_step == "writer"
    assert runs["t-3"].reason == "step_limit"


async def test_the_pieces_of_an_answer_are_not_read(fake_db, monkeypatch):
    fake_db.seed("logger_activity", record("t-1", "workflow_started", 5))
    fake_db.seed("logger_activity", *(record("t-1", "stream_chunk", 4, node_name="writer") for _ in range(50)))
    read, execute = [], FakeQuery.execute

    def count(self):
        read.extend(result := execute(self).data or [])
        return type("Result", (), {"data": result, "count": None})

    monkeypatch.setattr(FakeQuery, "execute", count)
    assert list(await shown()) == ["t-1"] and len(read) == 1


async def test_every_thread_that_waits_for_an_approval_is_found(fake_db):
    fake_db.seed("approvals", *({"thread_id": f"t-{n}", "status": "pending"} for n in range(2300)))
    fake_db.seed("approvals", {"thread_id": "answered", "status": "approved"})
    assert await approval_dal.list_all_pending_thread_ids() == {f"t-{n}" for n in range(2300)}


@pytest.mark.parametrize("service", ["slack", "telegram"])
async def test_a_run_from_a_channel_is_shown_and_stopped(run, client, service):  # noqa: F811
    run.plan, gate = [("send_mail", {"to": "a@example.com"})], Gate()
    run.before["agent"] = gate
    task = asyncio.create_task(workflow_executor.execute_from_trigger("wf-1", service, {"text": "go"}, thread_id="t-1"))
    await reached(gate)
    [item] = (await client.get("/observability/live-runs")).json()["data"]
    assert (item["thread_id"], item["workflow_name"], item["status"]) == ("t-1", "Mailer", "running")

    answer = (await client.post("/observability/live-runs/t-1/force-stop")).json()
    assert answer["stopped"]
    gate.go.set()
    with pytest.raises(RunStoppedError):
        await ended(task)
    assert run.ran == [] and (await client.get("/observability/live-runs")).json()["data"] == []


async def test_a_thread_is_searched_beyond_the_last_week(fake_db):
    fake_db.seed("logger_activity", record("t-1", "workflow_started", 60 * 24 * 30))
    assert len(await logger_activity_dal.list_activities(thread_id="t-1")) == 1
    assert await logger_activity_dal.list_activities(workflow_id="wf-1") == []
