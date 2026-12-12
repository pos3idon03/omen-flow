"""Every route that stops something says how it ended, as a value that the screens can compare."""

import pytest

from app.dtos.execution_dto import TerminateResponse
from app.features.workflow import stop, thread_lock
from app.features.workflow.stop import Outcome
from tests.features.approvals.test_a_stopped_run_never_acts import THREAD_ROUTES, send
from tests.features.approvals.test_nobody_asked import down
from tests.features.approvals.test_plans_ask import plan, three_steps  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND
from tests.features.approvals.test_stop_and_shutdown import job

OUTCOMES = ["ended", "not_yet", "not_begun", "over", "nothing", "unknown", "failed"]
BY_THREAD = [path.format("t-1") for path in THREAD_ROUTES.values()]
EVERY_PATH = ["/runs/r1/terminate", "/deep-agent/runs/r1/terminate", *BY_THREAD]


async def outcome(client, path: str) -> str:
    response = await client.post(path)
    assert response.status_code == 200
    return response.json()["outcome"]


def test_the_values_are_fixed():
    """The screens compare them, so a new or another one is a change for them too."""
    assert TerminateResponse.model_json_schema()["properties"]["outcome"]["enum"] == OUTCOMES
    assert [o.code for o in Outcome] == OUTCOMES


@pytest.mark.parametrize("path", EVERY_PATH)
@pytest.mark.parametrize("result", Outcome)
async def test_every_route_passes_every_outcome_on(client, fake_db, fake_redis, monkeypatch, path, result):
    async def stopped(id: str) -> Outcome:
        return result

    for name in ("stop_run", "stop_plan", "stop_thread"):
        monkeypatch.setattr(stop, name, stopped)
    body = (await client.post(path)).json()
    assert body["outcome"] == result.code
    if "terminated" in body:
        assert (body["terminated"], body["message"]) == (result.stopped, result.message)


@pytest.mark.parametrize("path", ["/runs/r1/terminate", *BY_THREAD])
async def test_a_waiting_run_has_ended(run, client, path):
    run.plan = [SEND]
    await job()
    assert await outcome(client, path) == "ended"


async def test_a_waiting_plan_has_ended(plan, team, client):  # noqa: F811
    three_steps(team)
    await plan()
    assert await outcome(client, "/deep-agent/runs/r1/terminate") == "ended"
    assert await outcome(client, "/deep-agent/runs/r1/terminate") == "over"


@pytest.mark.parametrize("path", ["/runs/r1/terminate", *BY_THREAD])
async def test_a_run_whose_thread_is_taken_has_not_ended_yet(run, client, path):
    run.plan = [SEND]
    await job()
    async with thread_lock.hold("t-1", run_id="r1"):
        assert await outcome(client, path) == "not_yet"


async def test_a_queued_run_has_not_begun(run, client):
    assert await outcome(client, f"/runs/{await send(client, 'execute', 'go')}/terminate") == "not_begun"


async def test_a_finished_run_is_over(run, client):
    await job()
    assert (await client.post("/runs/r1/terminate")).json() == {
        "terminated": False, "thread_id": "", "message": "Run already finished", "outcome": "over",
    }


async def test_what_nobody_knows(run, client):
    assert await outcome(client, "/runs/nobody/terminate") == "unknown"
    assert await outcome(client, "/threads/nobody/terminate") == "nothing"


@pytest.mark.parametrize("path", ["/runs/r1/terminate", *BY_THREAD])
async def test_a_stop_that_failed(run, client, monkeypatch, path):
    run.plan = [SEND]
    await job()
    for name in ("owner_of", "request_cancellation"):
        monkeypatch.setattr(stop, name, down)
    assert await outcome(client, path) == "failed"
