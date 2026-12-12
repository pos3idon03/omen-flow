"""A plan that waits, for a reviewer or for the user, ends for good with a stop: also when the flag has expired."""

import asyncio

import pytest

from app.features.agents import deep_agent_orchestrator, waiting_steps
from app.features.approvals import approval_manager, approval_resume
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import run_event_stream, workflow_executor
from app.features.workflow.run_event_stream import request_cancellation
from app.main import app
from app.utils.errors import RunStoppedError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_a_stopped_run_never_acts import (
    DELETE, MAIL, PLAN_THREAD, THREAD_ROUTES, for_the_sender, press, run_job, send,
)
from tests.features.approvals.test_nobody_asked import first_pass, statuses  # noqa: F401 (first_pass is for every test)
from tests.features.approvals.test_plans_ask import PLAN, plan, three_steps  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND
from tests.features.approvals.test_stop_and_shutdown import ended, job, reached, shut_down, slow

ASKS = "Could you please specify which customer you mean?"
STOPPED = "The question you answered was stopped, so your answer was not used. Send a new message to continue."
BY_RUN = "/deep-agent/runs/r1/terminate"
BY_PLAN = {"run": BY_RUN, **{name: path.format(PLAN_THREAD) for name, path in THREAD_ROUTES.items()}}
REQUEST = {"plan": {"steps": PLAN["steps"]}, "conversation_id": "conv-1", "original_intent": "Do it all"}


def messages(fake_db) -> list[str]:
    return [m["content"] for m in fake_db.rows("deep_agent_messages") if m["message_type"] == "execution_done"]


async def answer_plan(client, text: str = "The first one"):
    """The user answers the question of the paused plan in the app."""
    return await client.post("/deep-agent/runs/resume", json={
        **REQUEST, "resume_from_step": 2, "user_answer": text, "prior_context": "Looked.",
    })


async def start_plan(client) -> str:
    response = await client.post("/deep-agent/runs/start", json=REQUEST)
    assert response.status_code == 200
    return response.json()["run_id"]


async def run_plan_job(fake_redis, number: int = -1, job_try: int = 1) -> dict:
    found = [j for j in fake_redis.jobs if j.name.startswith("run_deep_agent")][number]
    return await getattr(worker, found.name)({"job_try": job_try}, *found.args, **found.kwargs)


@pytest.fixture
def paused(plan, team, client):  # noqa: F811
    """Run the plan until its second step asks the user. It has the run ``r1``."""
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(user_id="u", unrestricted=True)

    async def go():
        team.says("Looked.", ASKS, "Sent it.", "Noted.")
        assert (await plan())["status"] == "paused"

    return go


# -- 1: the step asks its reviewer ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", BY_PLAN)
@pytest.mark.parametrize("moment", ["approval", "event"])
async def test_a_stop_while_the_step_asks_ends_the_plan(
    plan, agents, team, rows, work, client, fake_db, fake_redis, monkeypatch, path, moment,  # noqa: F811
):
    """The step returns before the flag is looked at again."""
    monkeypatch.setattr(run_event_stream, "STOP_CHECK_SECONDS", 5)
    three_steps(team)
    gate = slow(monkeypatch, *{
        "approval": (approval_manager, "create_approval"), "event": (waiting_steps, "_say_it_waits"),
    }[moment])
    task = asyncio.create_task(plan())
    await reached(gate)
    assert (await press(client, BY_PLAN[path]))[0]
    gate.go.set()
    assert (await ended(task))["status"] == "terminated"
    assert plan.types()[-1] == "terminated" and plan.status() == "failed" and statuses(rows) == ["superseded"]
    assert len(messages(fake_db)) == 1
    fake_redis.redis.pass_time(hours=73)
    response = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert response.status_code == 409
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["superseded"] and await work() == [] and await plan.go_on() == [] and team.ran == []


@pytest.mark.parametrize("cut", ["shutdown", "time"])
@pytest.mark.parametrize("kind", ["reviewer", "user"])
async def test_a_stop_is_not_lost_when_the_job_is_cut_off_just_after_it_waits(
    plan, team, rows, client, fake_db, fake_redis, monkeypatch, cut, kind,  # noqa: F811
):
    """The app was told that the plan waits, and then the job ends before it can look at the flag."""
    team.says("Looked.", asks(call("send_mail", "c1", **MAIL)) if kind == "reviewer" else ASKS)
    monkeypatch.setattr(run_event_stream, "STOP_CHECK_SECONDS", 5)
    if cut == "time":
        monkeypatch.setattr(worker, "_DEEP_AGENT_LIMIT", 0.5)
    told, real = asyncio.Event(), run_event_stream.publish_event

    async def publish(run_id, event):
        result = await real(run_id, event)
        if event.get("waits_for_reviewer") or event["type"] == "execution_paused":
            await request_cancellation("r1")  # the route did not see the event yet
            told.set()
            await asyncio.sleep(10)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(run_event_stream, "publish_event", publish)
        patch.setattr(waiting_steps, "publish_event", publish)
        task = asyncio.create_task(plan())
        await asyncio.wait_for(told.wait(), 3)
        if cut == "shutdown":
            await shut_down(task)
        else:
            assert (await ended(task))["status"] == "terminated"
    if cut == "shutdown":
        result = await worker.run_deep_agent_execute({"job_try": 2}, "r1", PLAN, "conv-1", "u", "Do it all")
        assert result["status"] == "terminated"
    assert plan.types()[-1] == "terminated" and plan.status() == "failed" and rows("pending") == []


async def test_a_stop_as_the_step_asks_again_ends_the_plan(plan, team, rows, client, work, monkeypatch):  # noqa: F811
    """The agent was given its answer and asks its reviewer for the next action."""
    three_steps(team, asks(call("send_mail", "c2", to="b@example.com")))
    await plan()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    gate = slow(monkeypatch, waiting_steps, "_say_it_waits")
    task = asyncio.create_task(work())
    await reached(gate)
    assert (await press(client, BY_RUN))[0]
    gate.go.set()
    await ended(task)
    assert plan.types()[-1] == "terminated" and plan.status() == "failed" and rows("pending") == []


async def test_a_stopped_plan_is_told_once_and_leaves_a_newer_one_alone(
    plan, team, rows, client, work, answer, fake_db, fake_redis,  # noqa: F811
):
    """The job that goes on with it comes hours later, while the conversation has a new plan."""
    three_steps(team)
    await plan()
    await answer()
    assert (await press(client, BY_RUN))[0]
    fake_db.rows("deep_agent_conversations")[0]["status"] = "executing"  # by the new plan
    fake_redis.redis.pass_time(hours=2)
    assert [r["status"] for r in await plan.go_on()] == ["terminated"]
    assert plan.status() == "executing" and len(messages(fake_db)) == 1


# -- 2: the plan waits for the user ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", BY_PLAN)
@pytest.mark.parametrize("hours", [0, 73])
async def test_an_answer_to_a_stopped_plan_is_refused(
    paused, plan, team, client, fake_db, fake_redis, path, hours,  # noqa: F811
):
    await paused()
    seen = len(team.model.seen)
    assert (await press(client, BY_PLAN[path]))[0]
    assert plan.types()[-1] == "terminated" and plan.status() == "failed" and len(messages(fake_db)) == 1
    assert fake_db.rows("logger_activity")[-1]["event_type"] == "workflow_terminated"
    fake_redis.redis.pass_time(hours)
    response = await answer_plan(client)
    assert response.status_code == 409 and response.json()["detail"] == STOPPED
    stream = await client.post("/deep-agent/execute/resume/stream", json={
        **REQUEST, "resume_from_step": 2, "user_answer": "x", "prior_context": "",
    })
    assert STOPPED in stream.text and len(team.model.seen) == seen
    team.model.script[:] = ["A.", "B.", "C."]
    await start_plan(client)
    assert (await run_plan_job(fake_redis))["status"] == "completed"


@pytest.mark.parametrize("path", BY_PLAN)
async def test_a_queued_answer_does_not_survive_the_stop(
    paused, plan, team, client, fake_redis, path,  # noqa: F811
):
    await paused()
    seen = len(team.model.seen)
    run_id = (await answer_plan(client)).json()["run_id"]
    assert (await press(client, BY_PLAN[path]))[0]
    assert (await run_plan_job(fake_redis))["status"] in ("error", "terminated")
    assert len(team.model.seen) == seen and plan.status() == "failed"
    assert fake_redis.events(run_id)[-1]["type"] in ("error", "terminated")


@pytest.mark.parametrize("moment", ["queued", "at work"])
async def test_stopping_the_answer_ends_the_plan_it_was_for(
    paused, plan, team, client, fake_redis, monkeypatch, moment,  # noqa: F811
):
    await paused()
    run_id = (await answer_plan(client)).json()["run_id"]
    if moment == "at work":
        gate = slow(monkeypatch, deep_agent_orchestrator, "_run_step_to_stream")
        task = asyncio.create_task(run_plan_job(fake_redis))
        await reached(gate)
    assert (await press(client, f"/deep-agent/runs/{run_id}/terminate"))[0]
    assert (await (ended(task) if moment == "at work" else run_plan_job(fake_redis)))["status"] == "terminated"
    fake_redis.redis.pass_time(hours=73)
    assert (await answer_plan(client)).status_code == 409


async def test_a_paused_plan_that_was_answered_is_over(paused, plan, team, client, fake_db, fake_redis):  # noqa: F811
    await paused()
    await answer_plan(client)
    assert (await run_plan_job(fake_redis))["status"] == "completed" and plan.status() == "completed"
    fake_redis.redis.pass_time(hours=73)  # also when only the stored state knows
    for path in (BY_RUN, THREAD_ROUTES["thread"].format(PLAN_THREAD)):
        said, why = await press(client, path)
        assert not said and why
    assert plan.status() == "completed" and len(messages(fake_db)) == 1


async def test_a_stop_of_the_asker_leaves_the_answer_at_work_alone(
    paused, plan, team, client, fake_redis, monkeypatch,  # noqa: F811
):
    await paused()
    await answer_plan(client)
    gate = slow(monkeypatch, deep_agent_orchestrator, "_run_step_to_stream")
    task = asyncio.create_task(run_plan_job(fake_redis))
    await reached(gate)
    said, why = await press(client, BY_RUN)
    assert not said and why
    gate.go.set()
    assert (await ended(task))["status"] == "completed"


async def test_a_stop_just_before_the_plan_pauses_ends_it(paused, plan, team, client, fake_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(run_event_stream, "STOP_CHECK_SECONDS", 5)
    real, calls = deep_agent_orchestrator._persist_step_result, []

    async def persist(*args):
        calls.append(args)
        if len(calls) == 2:
            assert (await press(client, BY_RUN))[0]
        await real(*args)

    monkeypatch.setattr(deep_agent_orchestrator, "_persist_step_result", persist)
    team.says("Looked.", ASKS)
    assert (await plan())["status"] == "terminated"
    assert plan.types()[-1] == "terminated" and plan.status() == "failed" and len(messages(fake_db)) == 1


async def test_the_same_plan_started_again_can_be_answered(paused, plan, team, client, fake_redis):  # noqa: F811
    await paused()
    await press(client, BY_RUN)
    team.model.script[:] = ["Looked.", ASKS, "Sent it.", "Noted."]
    await start_plan(client)
    assert (await run_plan_job(fake_redis))["status"] == "paused"
    assert (await answer_plan(client)).status_code == 200
    assert (await run_plan_job(fake_redis))["status"] == "completed"


async def test_an_answer_whose_job_is_repeated_still_counts(
    paused, plan, team, client, fake_redis, monkeypatch,  # noqa: F811
):
    await paused()
    await answer_plan(client)
    with monkeypatch.context() as patch:
        gate = slow(patch, deep_agent_orchestrator, "_get_llm_with_fallback")
        task = asyncio.create_task(run_plan_job(fake_redis))
        await reached(gate)
        await shut_down(task)
    assert (await run_plan_job(fake_redis, job_try=2))["status"] == "completed"


@pytest.mark.parametrize("route", THREAD_ROUTES)
async def test_a_plan_queued_after_another_is_stopped_with_its_thread(plan, team, client, fake_redis, route):  # noqa: F811
    team.says("A.", "B.", "C.")
    assert (await plan())["status"] == "completed"
    first, second = await start_plan(client), await start_plan(client)
    assert (await press(client, THREAD_ROUTES[route].format(PLAN_THREAD)))[0]
    for number in (-2, -1):
        assert (await run_plan_job(fake_redis, number))["status"] == "terminated"
    assert len(team.model.seen) == 3 and first != second
    team.model.script[:] = ["A.", "B.", "C."]
    await start_plan(client)
    assert (await run_plan_job(fake_redis))["status"] == "completed"


async def test_a_paused_plan_from_before_is_not_said_to_be_stopped(paused, plan, client, agents):  # noqa: F811
    """Nothing durable says what it asked, so a late answer could not be refused."""
    await paused()
    for thread in [t for t in list(agents.storage) if t.startswith("plan-")]:
        del agents.storage[thread]
    said, why = await press(client, BY_RUN)
    assert not said and why


# -- 3 to 6 ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("route", THREAD_ROUTES)
async def test_every_queued_message_is_stopped_with_its_thread(run, client, fake_redis, route):
    await job()
    for text in ("one", "two", "three"):
        await send(client, "execute", text)
    assert (await press(client, THREAD_ROUTES[route].format("t-1")))[0]
    assert [(await run_job(fake_redis, n))["status"] for n in range(3)] == ["terminated"] * 3
    assert run.texts == ["go"]
    await send(client, "execute", "new")
    assert (await run_job(fake_redis, 3))["status"] == "completed" and run.texts == ["go", "new"]


async def test_the_run_that_would_go_on_after_the_answer_stands_for_the_question(run, rows, work, client):
    """The app knows it from the question, before anyone has answered."""
    run.plan = [SEND]
    await job()
    run_id = approval_resume.run_id_of(rows()[0])
    assert (await press(client, f"/runs/{run_id}/terminate"))[0]
    assert statuses(rows) == ["superseded"] and not (await run.state()).interrupts
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["superseded"] and run.ran == []


async def test_that_run_stands_for_the_plan_too(plan, team, rows, client):  # noqa: F811
    three_steps(team)
    await plan()
    assert (await press(client, f"/runs/{approval_resume.run_id_of(rows()[0])}/terminate"))[0]
    assert plan.types()[-1] == "terminated" and plan.status() == "failed" and statuses(rows) == ["superseded"]


async def test_an_old_answer_in_preparation_leaves_a_newer_question_alone(run, client, fake_redis, monkeypatch):
    """It was queued for a question that another message has answered since, and is stopped while it has the thread."""
    for_the_sender(monkeypatch)
    run.plan = [SEND, DELETE]
    await job()
    late = await send(client, "resume")
    await send(client, "resume")
    assert (await run_job(fake_redis, 1))["status"] == "interrupted"
    gate = slow(monkeypatch, workflow_executor, "_get_or_compile")
    task = asyncio.create_task(run_job(fake_redis))
    await reached(gate)
    assert (await press(client, f"/runs/{late}/terminate"))[0]
    assert (await ended(task))["status"] == "terminated"
    assert (await run.state()).interrupts and run.ran == ["guard_approved:send_mail"]


async def test_a_stop_during_the_second_try_of_a_step_is_no_error(run, client):
    """The graph failed once and goes on from its checkpoint when the stop comes."""
    run.plan, run.fail_early = [], True
    tries, real = [], asyncio.sleep

    async def boss():
        tries.append(1)
        if len(tries) == 2:
            await press(client, "/threads/t-1/terminate")
            await real(5)

    run.before["boss"] = boss
    with pytest.raises(RunStoppedError):
        await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1")
    assert len(tries) == 2
