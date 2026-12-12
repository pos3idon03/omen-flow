"""What was still missing for plans: half stored pauses, a store that is down, and plans of one conversation."""

import json

import pytest

from app.features.agents import deep_agent_orchestrator, waiting_steps
from app.features.queue import worker
from app.features.workflow import agent_tester, checkpoint_pool, pause_gate, stop
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_a_stopped_plan_stays_stopped import (  # noqa: F401 (fixtures)
    ASKS, BY_RUN, REQUEST, STOPPED, answer_plan, messages, paused, run_plan_job, start_plan,
)
from tests.features.approvals.test_a_stopped_run_never_acts import MAIL, PLAN_THREAD, press
from tests.features.approvals.test_plans_ask import PLAN, plan, three_steps  # noqa: F401

ANSWER = {**REQUEST, "resume_from_step": 2, "user_answer": "The first one", "prior_context": "Looked."}
NOT_READ = "I could not check the question you answered, so your answer was not used. Please try again in a moment."
NOT_QUEUED = "This cannot be started right now. Please try again in a moment."


async def stream(client, path: str, body: dict) -> list[dict]:
    response = await client.post(f"/deep-agent/{path}", json=body)
    assert response.status_code == 200
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def live(fake_db) -> list[str]:
    return [r["event_type"] for r in fake_db.rows("logger_activity") if r["thread_id"] == PLAN_THREAD]


# -- 1: the pause is stored in two steps ----------------------------------------------------------------------------------------

async def test_a_stop_claims_nothing_when_only_half_of_the_pause_was_stored(paused, client, monkeypatch):  # noqa: F811
    """The answer is looked up by the pause. Without that record a stop could not refuse it."""
    async def fail(*args):
        raise ConnectionError("purple elephant")

    with monkeypatch.context() as patch:
        patch.setattr(pause_gate, "set_pause_run", fail)
        await paused()
    said, why = await press(client, BY_RUN)
    assert not said and why
    assert (await answer_plan(client)).status_code == 200


# -- 2, 3: the store cannot be read ---------------------------------------------------------------------------------------------

@pytest.fixture
def store_down(monkeypatch):
    async def none():
        return None

    def go(configured: bool = True):
        for module in (checkpoint_pool, pause_gate):
            monkeypatch.setattr(module, "get_async_postgres_saver", none)
        if configured:
            monkeypatch.setenv("CHECKPOINT_DB_URI", "postgresql://checkpoints")
        else:
            monkeypatch.delenv("CHECKPOINT_DB_URI", raising=False)

    return go


async def test_an_answer_is_refused_for_now_while_the_store_is_down(
    paused, plan, team, client, fake_redis, store_down,  # noqa: F811
):
    """It is not known then whether the plan was stopped."""
    await paused()
    seen = len(team.model.seen)
    store_down()
    response = await answer_plan(client)
    assert response.status_code == 503 and response.json()["detail"] == NOT_READ
    assert [e.get("content") for e in await stream(client, "execute/resume/stream", ANSWER)] == [NOT_READ, None]
    assert fake_redis.jobs == [] and len(team.model.seen) == seen


async def test_without_a_store_an_answer_still_counts(paused, plan, client, store_down):  # noqa: F811
    """Nothing can be stopped for good then, as before."""
    await paused()
    store_down(configured=False)
    assert (await answer_plan(client)).status_code == 200


async def test_the_direct_stream_says_so_when_the_store_cannot_be_read(paused, team, client, monkeypatch):  # noqa: F811
    await paused()
    seen = len(team.model.seen)

    async def fail(*args):
        raise ConnectionError("purple elephant")

    monkeypatch.setattr(pause_gate, "pause_run", fail)
    events = await stream(client, "execute/resume/stream", ANSWER)
    assert [e["type"] for e in events] == ["error", "done"] and events[0]["content"] == NOT_READ
    assert len(team.model.seen) == seen


@pytest.mark.parametrize("path,body", [("runs/start", REQUEST), ("runs/resume", ANSWER)])
async def test_a_queue_that_is_down_is_not_described(paused, client, fake_redis, monkeypatch, path, body):  # noqa: F811
    async def fail(*args, **kwargs):
        raise ConnectionError("purple elephant")

    monkeypatch.setattr(fake_redis.arq_pool, "enqueue_job", fail)
    response = await client.post(f"/deep-agent/{path}", json=body)
    assert response.status_code == 503 and response.json()["detail"] == NOT_QUEUED


@pytest.mark.parametrize("where", ["the plan", "its step", "its agent"])
async def test_the_direct_stream_does_not_describe_an_error(paused, client, monkeypatch, where):  # noqa: F811
    async def fail(*args, **kwargs):
        raise ConnectionError("purple elephant")
        yield

    if where == "the plan":
        monkeypatch.setattr(deep_agent_orchestrator, "_run_step", fail)
    else:
        name = "run_standalone_agent_stream" if where == "its step" else "_agent_events"
        monkeypatch.setattr(agent_tester, name, fail)
    events = await stream(client, "execute/stream", REQUEST)
    told = [e["content"] for e in events if e["type"] in ("error", "step_error")]
    assert told and "purple elephant" not in str(events)


# -- 4: the direct stream -------------------------------------------------------------------------------------------------------

async def test_a_plan_streamed_after_a_stopped_one_can_be_answered(paused, plan, team, client):  # noqa: F811
    """Both pause at the same step of the same plan."""
    await paused()
    assert (await press(client, BY_RUN))[0]
    assert (await answer_plan(client)).json()["detail"] == STOPPED
    team.model.script[:] = ["Looked.", ASKS, "Sent it.", "Noted."]
    assert (await stream(client, "execute/stream", REQUEST))[-1]["type"] == "execution_paused"
    events = await stream(client, "execute/resume/stream", ANSWER)
    assert events[-1]["type"] == "done" and not any(e["type"] == "error" for e in events)


async def test_the_pause_is_stored_before_the_stream_says_so(paused, team, client):  # noqa: F811
    """The answer may come at once."""
    await paused()
    assert (await press(client, BY_RUN))[0]
    team.model.script[:] = ["Looked.", ASKS]
    async for event in deep_agent_orchestrator.stream_execute(PLAN, "conv-1", "u", "Do it all"):
        if "execution_paused" in event:
            await waiting_steps.asker_of(PLAN, "conv-1", 2)  # raises for a stopped plan
            return
    raise AssertionError("the plan did not pause")


# -- 5: a newer plan ------------------------------------------------------------------------------------------------------------

@pytest.fixture
def newer(paused, plan, team, fake_redis, client):  # noqa: F811
    """``r1`` waits for the user, and then the conversation gets another plan, which ends or waits."""
    async def go(how: str) -> None:
        await paused()
        if how == "waits":
            team.model.script[:] = ["Looked.", asks(call("send_mail", "c9", **MAIL))]
            assert (await worker.run_deep_agent_execute({}, "r2", PLAN, "conv-1", "u", "other"))["status"] == "waiting"
            return
        team.model.script[:] = ["A.", "B.", "C."]
        if how == "streamed":
            assert (await stream(client, "execute/stream", REQUEST))[-1]["type"] == "done"
        else:
            await start_plan(client)
            assert (await run_plan_job(fake_redis))["status"] == "completed"

    return go


@pytest.mark.parametrize("how", ["completed", "waits", "streamed"])
async def test_stopping_an_older_plan_leaves_the_newer_one_alone(newer, plan, client, fake_db, how):  # noqa: F811
    await newer(how)
    before = plan.status(), live(fake_db), messages(fake_db)
    assert (await press(client, BY_RUN))[0]
    assert plan.types()[-1] == "terminated"
    assert (plan.status(), live(fake_db), messages(fake_db)) == before
    assert (await answer_plan(client)).status_code == 409


async def test_the_newest_plan_is_shown_as_stopped(newer, plan, client, fake_db):  # noqa: F811
    await newer("waits")
    assert (await press(client, "/deep-agent/runs/r2/terminate"))[0]
    assert plan.status() == "failed" and live(fake_db)[-1] == "workflow_terminated" and len(messages(fake_db)) == 1


async def test_a_plan_stopped_in_the_queue_is_newer_than_one_that_has_run(paused, plan, team, client, fake_redis):  # noqa: F811
    team.says("A.", "B.", "C.")
    await start_plan(client)
    await run_plan_job(fake_redis)
    run_id = await start_plan(client)
    assert (await press(client, f"/deep-agent/runs/{run_id}/terminate"))[0]
    assert (await run_plan_job(fake_redis))["status"] == "terminated"
    assert plan.status() == "failed"


async def test_what_may_be_partly_done_is_said_also_after_a_newer_plan(
    plan, team, client, fake_db, monkeypatch,  # noqa: F811
):
    """Nobody else would tell the user."""
    three_steps(team)
    await plan()
    team.model.script[:] = ["A.", "B.", "C."]
    await worker.run_deep_agent_execute({}, "r2", PLAN, "conv-1", "u", "other")

    async def cut_off(approvals):
        return approvals[0], "It may already be partly done."

    monkeypatch.setattr(stop, "cut_off_action", cut_off)
    assert (await press(client, BY_RUN))[0]
    assert "partly done" in messages(fake_db)[-1] and plan.status() == "completed"
