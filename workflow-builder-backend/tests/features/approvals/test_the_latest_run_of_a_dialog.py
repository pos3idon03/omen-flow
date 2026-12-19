"""The dialog of a workflow finds the caller's latest run again, at work or ended, and never that of somebody else."""

import asyncio

import pytest

from app.features.approvals.approval_manager import resolve_approval
from app.features.queue import worker
from app.features.workflow.chat_turns import UNKNOWN_END
from app.features.workflow.run_publisher import publish_event
from tests.features.approvals.test_stopped_runs import SEND, Gate, reached

START = {"workflow_id": "wf-1", "message": "Do it"}


@pytest.fixture
def dialog(run, client, fake_redis, as_role):
    as_role("Admin", "ann")

    class Dialog:
        async def start(self, **more) -> dict:
            response = await client.post("/runs/start", json={**START, **more})
            assert response.status_code == 200, response.text
            return response.json()

        async def latest(self, workflow_id="wf-1"):
            response = await client.get(f"/workflows/{workflow_id}/my-latest-run")
            assert response.status_code == 200, response.text
            return response.json()

        async def work(self):
            job = fake_redis.jobs[0]
            try:
                return await getattr(worker, job.name)({"job_try": 1}, *job.args, **job.kwargs)
            finally:
                fake_redis.jobs.remove(job)

    return Dialog()


def of(begun: dict, **more) -> dict:
    return {
        "run_id": begun["run_id"], "thread_id": begun["thread_id"], "message": "Do it", "is_running": False,
        "is_waiting": False, "open_question": None, "response": None, "error": None, **more,
    }


async def test_nothing_was_started(dialog):
    assert await dialog.latest() is None


async def test_a_run_that_waits_in_the_queue_is_running(dialog):
    begun = await dialog.start()
    latest = await dialog.latest()
    assert latest.pop("started_at") and latest == of(begun, is_running=True)


async def test_a_run_at_work_is_running_and_then_has_its_answer(run, dialog):
    run.before["agent"] = Gate()
    begun = await dialog.start()
    task = asyncio.create_task(dialog.work())
    await reached(run.before["agent"])
    assert (await dialog.latest())["is_running"]
    run.before["agent"].go.set()
    await task
    latest = await dialog.latest()
    assert latest["run_id"] == begun["run_id"] and not latest["is_running"] and latest["error"] is None


@pytest.mark.parametrize("event,shown", [
    ({"type": "done", "response": "Hello"}, {"response": "Hello"}),
    ({"type": "error", "message": "It broke"}, {"error": "It broke"}),
    ({"type": "terminated", "message": "Stopped"}, {"error": "Stopped"}),
])
async def test_how_it_ended(dialog, fake_redis, event, shown):
    begun = await dialog.start()
    fake_redis.jobs.clear()
    await publish_event(begun["run_id"], event)
    latest = await dialog.latest()
    assert latest.pop("started_at") and latest == of(begun, **shown)


async def test_a_run_that_died_is_not_running_for_ever(dialog, fake_redis):
    await dialog.start()
    fake_redis.jobs.clear()
    latest = await dialog.latest()
    assert not latest["is_running"] and latest["error"] == UNKNOWN_END


async def test_the_end_is_known_when_the_events_are_gone(run, dialog, fake_redis):
    await dialog.start()
    await dialog.work()
    fake_redis.redis.pass_time(2)
    latest = await dialog.latest()
    assert latest["error"] is None and latest["response"] is not None and not latest["is_running"]


@pytest.mark.parametrize("hours", [0, 2])
async def test_a_run_that_waits_for_a_person_says_so_also_when_its_events_are_gone(run, dialog, fake_redis, hours):
    run.plan = [SEND]
    begun = await dialog.start()
    await dialog.work()
    told = fake_redis.events(begun["run_id"])[-1]
    fake_redis.redis.pass_time(hours)
    latest = await dialog.latest()
    asked = latest.pop("open_question")
    assert latest.pop("started_at") and latest == {key: v for key, v in of(begun, is_waiting=True).items() if key != "open_question"}
    for key in ("type", "thread_id", "interrupt_id", "interrupt_prompt", "interrupt_type", "resume_run_id"):
        assert asked[key] == told[key]
    assert asked["workflow_id"] == "wf-1"


async def test_a_question_that_was_answered_is_not_open_any_more(run, dialog, client, fake_db, fake_redis):
    run.plan = [SEND]
    await dialog.start()
    await dialog.work()
    await resolve_approval(fake_db.rows("approvals")[0]["id"], "approved", None, None)
    assert (await dialog.latest())["is_running"]
    await dialog.work()
    latest = await dialog.latest()
    assert not latest["is_waiting"] and latest["error"] is None and latest["response"] is not None


async def test_the_turn_of_a_conversation_is_not_one_of_the_dialog(dialog, fake_db):
    chat = "00000000-0000-0000-0000-0000000000a1"
    fake_db.seed("chat_conversations", {"id": chat, "user_id": "ann", "title": "t"})
    await dialog.start(conversation_id=chat)
    assert await dialog.latest() is None


async def test_nobody_sees_the_run_of_somebody_else(dialog, as_role, client):
    await dialog.start()
    as_role("Admin", "boss")
    assert await dialog.latest() is None
    as_role("User", "eve")
    assert (await client.get("/workflows/wf-1/my-latest-run")).status_code == 403


async def test_the_same_request_again_does_not_bring_an_older_run_back(dialog):
    request_id = "00000000-0000-0000-0000-0000000000b1"
    await dialog.start(request_id=request_id)
    newer = await dialog.start()
    await dialog.start(request_id=request_id)
    assert (await dialog.latest())["run_id"] == newer["run_id"]
