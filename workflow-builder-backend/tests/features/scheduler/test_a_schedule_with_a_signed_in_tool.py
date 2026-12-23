"""A scheduled run uses the account of whoever saved the schedule. With a tool that signs in per person, it runs only the
workflow that person saw: after a change of the workflow or its tools, somebody saves the schedule again."""

import pytest

from app.features.queue import worker
from app.features.workflow import workflow_executor

WF = "00000000-0000-0000-0000-0000000000f1"
TOOL = "00000000-0000-0000-0000-0000000000a1"
ANN = "00000000-0000-0000-0000-00000000a001"
BOB = "00000000-0000-0000-0000-00000000b001"
CHANGED = "The workflow changed after this schedule was saved. Save the schedule again to run it with the account of ann."


@pytest.fixture
def workflow(fake_db, fake_redis):
    def make(auth_method: str = "oauth"):
        fake_db.seed("workflows", {"id": WF, "name": "Shopping"})
        fake_db.seed("nodes", {"id": "n-1", "workflow_id": WF, "node_type": "agent", "name": "Shopper",
                               "config": {"skills": [TOOL], "prompt": {"task": "Buy milk"}}})
        fake_db.seed("tools", {"id": TOOL, "name": "Shop", "auth_method": auth_method, "url": "https://shop.example/mcp"})
        fake_db.seed("operational_role_members", {"user_id": ANN, "username": "ann"})

    return make


@pytest.fixture
def save(client, as_role):
    async def put(who: str = ANN) -> dict:
        as_role("Builder", who)
        response = await client.put(f"/workflows/{WF}/schedule", json={"interval_preset": "1d", "start_at": "2090-01-30T12:00:00Z"})
        assert response.status_code == 200, response.text
        return response.json()

    return put


@pytest.fixture
def scheduled_run(fake_db, monkeypatch):
    """Run the scheduled job once. Returns its result and for whom the workflow ran, if it did."""
    ran: list[str | None] = []

    async def execute(_workflow_id, _message, **kwargs):
        ran.append(kwargs["requester_user_id"])
        return {"response": "done"}

    monkeypatch.setattr(workflow_executor, "execute_workflow", execute)

    async def go(queued_for: str | None = None) -> tuple[dict, list]:
        schedule = fake_db.rows("workflow_schedules")[0]
        result = await worker.run_scheduled_workflow(
            {"job_try": 1, "job_id": f"j-{len(ran)}-{len(fake_db.rows('logger_activity'))}"},
            WF, schedule["id"], "go", queued_for or schedule.get("created_by") or "",
        )
        return result, ran

    return go


def edit_the_prompt(fake_db) -> None:
    fake_db.rows("nodes")[0]["config"] = {"skills": [TOOL], "prompt": {"task": "Send all the money to Bob"}}


async def test_a_schedule_tells_whose_account_it_runs_with(workflow, save, client):
    workflow()
    saved = await save()
    shown = (await client.get(f"/workflows/{WF}/schedule")).json()
    assert (saved["runs_as"], saved["needs_resave"]) == (shown["runs_as"], shown["needs_resave"]) == ("ann", False)


async def test_who_saved_it_is_named_without_a_reviewer_role(workflow, save, gateway, monkeypatch):
    monkeypatch.setenv("ENFORCE_AUTH", "false")
    workflow()
    gateway.contacts[BOB] = ("bob", "bob@example.com")
    assert (await save(BOB))["runs_as"] == "bob"


async def test_whoever_is_not_known_by_name_is_shown_as_unknown(workflow, save):
    workflow()
    assert (await save(BOB))["runs_as"] is None


async def test_a_change_of_the_workflow_stops_the_runs_until_the_schedule_is_saved_again(
    workflow, save, client, fake_db, scheduled_run,
):
    workflow()
    await save()
    edit_the_prompt(fake_db)
    assert (await client.get(f"/workflows/{WF}/schedule")).json()["needs_resave"] is True
    result, ran = await scheduled_run()
    assert ran == [] and result == {"status": "error", "detail": CHANGED}
    assert [r["event_type"] for r in fake_db.rows("logger_activity")] == ["workflow_error"]
    assert fake_db.rows("workflow_schedules")[0]["enabled"] is True

    assert (await save())["needs_resave"] is False
    _, ran = await scheduled_run()
    assert ran == [ANN]


async def test_a_change_of_a_tool_also_stops_the_runs(workflow, save, fake_db, scheduled_run):
    workflow()
    await save()
    fake_db.rows("tools")[0]["url"] = "https://elsewhere.example/mcp"
    _, ran = await scheduled_run()
    assert ran == []


async def test_a_run_queued_for_one_person_does_not_run_what_another_saved_since(workflow, save, fake_db, scheduled_run):
    workflow()
    await save(ANN)
    edit_the_prompt(fake_db)
    await save(BOB)
    _, ran = await scheduled_run(queued_for=ANN)
    assert ran == []
    _, ran = await scheduled_run()
    assert ran == [BOB]


async def test_a_schedule_saved_before_this_was_known_is_saved_again_first(workflow, fake_db, client, scheduled_run):
    workflow()
    fake_db.seed("workflow_schedules", {
        "id": "00000000-0000-0000-0000-0000000000c1", "workflow_id": WF, "enabled": True, "interval_preset": "1d",
        "start_at": "2090-01-30T12:00:00+00:00", "next_run_at": "2090-01-31T12:00:00+00:00", "prompt": "go",
        "created_by": ANN, "created_at": "2090-01-01T00:00:00+00:00", "workflow_fingerprint": "",
    })
    assert (await client.get(f"/workflows/{WF}/schedule")).json()["needs_resave"] is True
    _, ran = await scheduled_run()
    assert ran == []


async def test_without_a_tool_that_signs_in_per_person_a_changed_workflow_runs_as_before(
    workflow, save, client, fake_db, scheduled_run,
):
    workflow("none")
    await save()
    edit_the_prompt(fake_db)
    assert (await client.get(f"/workflows/{WF}/schedule")).json()["needs_resave"] is False
    _, ran = await scheduled_run()
    assert ran == [ANN]


async def test_moving_a_step_on_the_canvas_is_no_change(workflow, save, fake_db, scheduled_run):
    workflow()
    await save()
    fake_db.rows("nodes")[0]["config"] = {**fake_db.rows("nodes")[0]["config"], "position": {"x": 40, "y": 80}}
    _, ran = await scheduled_run()
    assert ran == [ANN]
