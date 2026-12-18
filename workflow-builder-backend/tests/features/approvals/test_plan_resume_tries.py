"""A job that goes on with a plan runs again only when nothing of it had begun, and it always ends."""

import asyncio

import pytest

from app.features.agents import deep_agent_orchestrator
from app.features.queue import worker
from app.features.workflow.run_event_stream import begun_thread, request_cancellation
from tests.features.approvals.test_plans_ask import NOTE, SEND, plan, three_steps  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached, shut_down, slow

RESTARTED = {"type": "error", "content": worker.RESTARTED_MESSAGE}


@pytest.fixture
async def go_on(plan, team, rows, client, work, fake_redis):  # noqa: F811
    """The second step is done after its approval. Each call is one try of the job that goes on with the third."""
    three_steps(team)
    await plan()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    await work()
    [job] = [j for j in fake_redis.jobs if j.name == "run_deep_agent_resume"]
    assert team.ran == [SEND] and plan.types()[-1] == "step_clarification"

    def attempt(number: int = 1):
        return asyncio.create_task(worker.run_deep_agent_resume({"job_try": number}, *job.args, **job.kwargs))

    return attempt


async def test_cut_off_before_it_began_it_runs_again(plan, go_on, team, rows, fake_redis, monkeypatch):  # noqa: F811
    gate = slow(monkeypatch, deep_agent_orchestrator, "_get_llm_with_fallback")
    task = go_on()
    await reached(gate)
    await shut_down(task)
    jobs = len(fake_redis.jobs)
    assert (await ended(go_on(2)))["status"] == "completed"
    assert team.ran == [SEND, NOTE] and plan.types()[-1] == "done" and plan.status() == "completed"
    assert plan.types().count("step_done") == 3 and rows("pending") == [] and len(fake_redis.jobs) == jobs


async def test_cut_off_after_it_began_it_is_only_recorded(plan, go_on, team, rows, fake_db, fake_redis):  # noqa: F811
    gate = team.during["create_note"] = Gate()
    task = go_on()
    await reached(gate)
    await shut_down(task)
    seen, jobs = len(team.model.seen), len(fake_redis.jobs)
    assert await ended(go_on(2)) == {"status": "restarted"}
    assert await ended(go_on(3)) == {"status": "already_finished"}
    assert team.ran == [SEND, NOTE] and len(team.model.seen) == seen and len(fake_redis.jobs) == jobs
    assert plan.events()[-1] == RESTARTED and plan.status() == "failed" and rows("pending") == []
    assert worker.RESTARTED_MESSAGE in fake_db.rows("deep_agent_messages")[-1]["content"]


async def test_after_a_crash_it_is_only_recorded(plan, go_on, team):  # noqa: F811
    """Nothing was cancelled, and nothing was recorded."""
    gate = team.during["create_note"] = Gate()
    lost = go_on()
    await reached(gate)
    async with asyncio.timeout(5):
        while plan.types()[-1] != "tool_call":  # a run that has crashed sends nothing after the other has begun
            await asyncio.sleep(0)
    assert await ended(go_on(2)) == {"status": "restarted"}
    assert team.ran == [SEND, NOTE] and plan.events()[-1] == RESTARTED
    await shut_down(lost)


async def test_cut_off_as_the_last_step_is_reported_it_is_recorded(plan, go_on, team, monkeypatch):  # noqa: F811
    gate = slow(monkeypatch, deep_agent_orchestrator, "_report_step")
    task = go_on()
    await reached(gate)
    await shut_down(task)
    assert plan.types()[-1] == "step_clarification"
    assert await ended(go_on(2)) == {"status": "restarted"}
    assert plan.events()[-1] == RESTARTED and plan.status() == "failed" and team.ran == [SEND]


async def test_a_shutdown_after_the_next_question_keeps_it(plan, team, rows, client, work, answer, fake_redis):  # noqa: F811
    """The third step waits for a reviewer too. The job was cut off before it could return."""
    from tests.features.approvals.agent_kit import asks, call

    mail = {"to": "a@example.com"}
    three_steps(team, "Mail sent.", asks(call("send_mail", "c2", **mail)), "Sent again.")
    await plan()
    await answer()
    [job] = [j for j in fake_redis.jobs if j.name == "run_deep_agent_resume"]
    await worker.run_deep_agent_resume({}, *job.args, **job.kwargs)
    result = await worker.run_deep_agent_resume({"job_try": 2}, *job.args, **job.kwargs)
    assert result == {"status": "already_finished"} and len(rows("pending")) == 1
    assert plan.events()[-1]["waits_for_reviewer"] and plan.status() == "executing"


async def test_stopped_before_it_began_it_does_nothing(plan, go_on, team, monkeypatch):  # noqa: F811
    gate = slow(monkeypatch, deep_agent_orchestrator, "_get_llm_with_fallback")
    task = go_on()
    await reached(gate)
    await request_cancellation("r1")
    await shut_down(task)
    assert (await ended(go_on(2)))["status"] == "terminated"
    assert team.ran == [SEND] and plan.types()[-1] == "terminated"


async def test_one_that_never_gets_to_begin_still_ends(plan, go_on, team, monkeypatch):  # noqa: F811
    for number in range(1, worker.RUN_TRIES + 1):
        with monkeypatch.context() as patch:
            gate = slow(patch, deep_agent_orchestrator, "_get_llm_with_fallback")
            task = go_on(number)
            await reached(gate)
            await shut_down(task)
    assert await ended(go_on(worker.RUN_TRIES + 1)) == {"status": "restarted"}
    assert team.ran == [SEND] and plan.events()[-1] == RESTARTED and plan.status() == "failed"


async def test_one_that_takes_too_long_to_begin_ends_on_record(plan, go_on, monkeypatch):  # noqa: F811
    monkeypatch.setattr(worker, "_DEEP_AGENT_LIMIT", 0.1)
    slow(monkeypatch, deep_agent_orchestrator, "_get_llm_with_fallback")
    assert await ended(go_on()) == {"status": "error", "detail": worker.TOO_LONG_MESSAGE}
    assert plan.events()[-1]["content"] == worker.TOO_LONG_MESSAGE and plan.status() == "failed"


async def test_the_first_job_of_the_plan_is_marked_as_before(plan, go_on):  # noqa: F811
    assert await begun_thread("r1")


def test_arq_gives_it_the_tries():
    [job] = [f for f in worker.WorkerSettings.functions if getattr(f, "name", "") == "run_deep_agent_resume"]
    assert job.max_tries > worker.RUN_TRIES
