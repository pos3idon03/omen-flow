"""An answer reaches only the action it was shown for, and is never lost or contradicted."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import approval_dal
from app.features.approvals import approval_formatter, approval_manager, approval_resume
from app.features.auth.context import AuthContext
from app.features.queue import queue_manager, worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import pause_gate, routing_agent, workflow_executor
from app.graph.nodes.agent_node.tool_execution import build_guard_data
from app.utils.errors import BackpressureError

OUT_OF_DATE = "This request is out of date, so nothing was approved."
SEND = ("send_mail", {"to": "a@example.com"})
DELETE = ("delete_record", {"id": "7"})


@pytest.fixture
def rows(fake_db):
    return lambda: fake_db.rows("approvals")


def user(monkeypatch, *, role=None, unrestricted=False, user_id=None) -> AuthContext:
    ctx = AuthContext(unrestricted=unrestricted, user_id=user_id or str(uuid.uuid4()), platform_role=role)
    monkeypatch.setattr(AuthContext, "dev_unrestricted", classmethod(lambda cls: ctx))
    return ctx


def buttons(message) -> list[str]:
    return [e["value"] for b in message.blocks if b["type"] == "actions" for e in b["elements"]]


# -- 1. the old message cannot approve the new action ---------------------------------------------------

@pytest.mark.parametrize("second,allowed", [
    (DELETE, "guard_approved:delete_record"),  # the same agent asks again
    ("gate", "gate:approved"),  # the next pause is at another place
])
@pytest.mark.parametrize("nested", [False, True])
async def test_an_old_message_cannot_approve_a_newer_action(run, work, slack, slack_channel, slack_api, rows, second, allowed, nested):
    if nested:
        run.nest()
    await run.start(SEND, second)
    await run.replace_pause()
    await run.announce()
    assert run.ran == ["guard_approved:send_mail"]

    old, new = rows()
    assert (old["status"], new["status"]) == ("superseded", "pending")
    assert old["interrupt_data"]["interrupt_id"] != new["interrupt_data"]["interrupt_id"]
    first, second_message = slack.sent  # the new action has its own message
    assert buttons(second_message)[0] == f"{new['id']}|approved"

    await slack.click(slack_channel, buttons(first)[0])
    assert await work() == [] and run.ran == ["guard_approved:send_mail"]
    assert slack_api.responses == [{"text": OUT_OF_DATE, "replace_original": "true"}]
    assert [r["status"] for r in rows()] == ["superseded", "pending"]

    await slack.click(slack_channel, buttons(second_message)[0])
    await work()
    assert run.ran == ["guard_approved:send_mail", allowed]


async def test_the_app_is_told_too(run, client, rows, monkeypatch):
    user(monkeypatch, unrestricted=True)
    await run.start(SEND, DELETE)
    await run.replace_pause()
    await run.announce()
    r = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert r.status_code == 409 and r.json()["detail"] == OUT_OF_DATE


async def test_a_pause_that_ended_unnoticed_is_found_out_by_the_click(run, work, slack, slack_channel, slack_api, rows):
    """The row is still pending, but the graph has moved on."""
    await run.start(SEND, DELETE)
    await run.replace_pause("no")
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    assert await work() == [] and run.ran == ["guard_rejected:send_mail"]
    assert rows()[0]["status"] == "superseded"
    assert slack_api.responses == [{"text": OUT_OF_DATE, "replace_original": "true"}]


async def test_a_queued_answer_that_comes_too_late_reaches_nothing(run, work, slack, slack_channel, rows, fake_redis):
    await run.start(SEND, DELETE)
    row = rows()[0]
    await slack.click(slack_channel, f"{row['id']}|approved")
    await run.replace_pause("no")

    [result] = await work()
    assert result == {"status": "out_of_date"} and run.ran == ["guard_rejected:send_mail"]
    assert rows()[0]["status"] == "superseded"
    run_id = fake_redis.jobs[0].args[0]
    assert fake_redis.events(run_id)[-1] == {"type": "error", "message": OUT_OF_DATE}
    assert slack.sent[-1].channel == "C1" and OUT_OF_DATE in slack.sent[-1].text


@pytest.mark.parametrize("nested", [False, True])
async def test_the_graph_itself_refuses_a_pause_that_ended(run, rows, monkeypatch, work, slack, slack_channel, nested):
    """The last line: the check passed, then someone else answered first."""
    if nested:
        run.nest()
    await run.start(SEND, DELETE)
    stale = await run.pause_id()
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    await run.replace_pause("no")

    async def believes_it_waits(*a, **k):
        return {stale: pause_gate.WaitingPause(stale, {}, False)}

    monkeypatch.setattr(pause_gate, "waiting_pauses", believes_it_waits)
    assert await work() == [{"status": "out_of_date"}]
    assert run.ran == ["guard_rejected:send_mail"] and rows()[0]["status"] == "superseded"


async def test_two_questions_in_one_step_have_their_own_ids_even_in_a_subgraph(run):
    for nested in (False, True):
        if nested:
            run.nest()
        run.thread_id = f"t-{nested}"
        await run.start(SEND, DELETE)
        first = await run.pause_id()
        assert first == await run.pause_id()
        await run.replace_pause()
        assert await run.pause_id() != first


# -- 1. which row a pause uses -------------------------------------------------------------------------------

async def test_the_same_pause_keeps_its_request(run, rows, slack):
    await run.start(SEND)
    await run.announce()
    assert len(rows()) == 1 and len(slack.sent) == 1


async def test_a_request_from_before_this_version_works_while_it_is_current(run, rows, work, slack, slack_channel, slack_api):
    """Old rows hold no pause id: they count only while the graph shows exactly what they showed."""
    await run.start(SEND, DELETE)
    old = rows()[0]
    del old["interrupt_data"]["interrupt_id"]
    await slack.click(slack_channel, f"{old['id']}|approved")
    await work()
    assert run.ran == ["guard_approved:send_mail"]

    run.thread_id, run.ran = "t-2", []
    await run.start(SEND, DELETE)
    old = rows()[-1]
    old["interrupt_data"]["tool_args"] = {"to": "someone else"}
    del old["interrupt_data"]["interrupt_id"]
    await slack.click(slack_channel, f"{old['id']}|approved")
    assert await work() == [] and run.ran == []
    assert slack_api.responses[-1]["text"] == OUT_OF_DATE


async def test_an_unreadable_graph_leaves_the_decision_to_the_worker(run, rows, work, slack, slack_channel, monkeypatch):
    """Slack waits three seconds, so a slow check must not hold the click."""
    await run.start(SEND)

    async def slow(*a, **k):
        await asyncio.sleep(30)

    monkeypatch.setattr(approval_manager, "PAUSE_CHECK_SECONDS", 0.01)
    with monkeypatch.context() as m:
        m.setattr(pause_gate, "find_waiting_pause", slow)
        assert (await slack.click(slack_channel, f"{rows()[0]['id']}|approved")).status_code == 200
    await work()
    assert run.ran == ["guard_approved:send_mail"]


# -- 2. requests without a role, and runs from a personal bot --------------------------------------------------

@pytest.mark.parametrize("role,unrestricted,seen", [
    ("Builder", False, True), ("Admin", False, True), ("SuperAdmin", False, True),
    (None, True, True), ("Viewer", False, False),
])
async def test_requests_without_a_role_are_listed_for_builders(run, client, rows, monkeypatch, role, unrestricted, seen):
    await run.start(SEND)
    user(monkeypatch, role=role, unrestricted=unrestricted)
    body = (await client.get("/approvals/categorised")).json()
    assert [a["id"] for a in body["to_give"]] == ([rows()[0]["id"]] if seen else [])


async def test_the_list_works_without_signing_in(run, client, rows):
    """ENFORCE_AUTH=false: the caller's id is "dev-local-user", not a UUID."""
    await run.start(SEND)
    r = await client.get("/approvals")
    assert r.status_code == 200 and r.json()["total"] == 1


async def test_a_run_resumed_by_a_personal_bot_belongs_to_its_owner(monkeypatch, fake_db, slack_channel, fake_redis, slack):
    owner, seen = str(uuid.uuid4()), []

    async def resume(*a, **k):
        seen.append(k.get("requester_user_id"))
        return {"response": "ok"}

    monkeypatch.setattr(workflow_executor, "resume_workflow", resume)
    fake_db.seed("pending_interrupts", {
        "channel_id": "chan-sl-1", "sender_key": "C7:1.0:U9", "workflow_id": "wf-1", "thread_id": "t-1",
        "interrupt_prompt": "Which?", "resolved": False,
    })
    payload = {"slack_channel": "C7", "thread_ts": "1.0", "ts": "1.0", "slack_user_id": "U9", "is_dm": False}
    result = await routing_agent._try_resume_interrupt(
        {**slack_channel, "user_id": owner}, "chan-sl-1", "slack", "C7:1.0:U9", "yes", {}, payload,
    )
    assert result["status"] == "resumed" and seen == [owner]


# -- 3. who may answer in the app ---------------------------------------------------------------------------------

@pytest.mark.parametrize("role,member,needs_role,code", [
    ("Viewer", False, True, 403),  # a requester who is not in the role
    ("Viewer", True, True, 200),  # a requester who is
    ("SuperAdmin", False, True, 403),  # the role decides, not the platform role
    ("Builder", False, False, 200), ("Viewer", False, False, 403),
])
async def test_only_the_right_people_may_answer(run, client, fake_db, rows, fake_redis, monkeypatch, role, member, needs_role, code):
    await run.start(SEND)
    ctx, op_role = user(monkeypatch, role=role), str(uuid.uuid4())
    rows()[0].update(requested_by=ctx.user_id, operational_role_id=op_role if needs_role else None)
    if member:
        fake_db.seed("operational_role_members", {"role_id": op_role, "user_id": ctx.user_id, "username": "u"})
    r = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert r.status_code == code
    assert rows()[0]["status"] == ("approved" if code == 200 else "pending")
    assert len(fake_redis.jobs) == (code == 200)


async def test_an_unrestricted_caller_may_answer_anything(run, client, rows):
    await run.start(SEND)
    rows()[0]["operational_role_id"] = str(uuid.uuid4())
    r = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "rejected"})
    assert r.status_code == 200 and rows()[0]["status"] == "rejected"
    assert rows()[0].get("resolved_by") is None  # "dev-local-user" does not fit a UUID column


# -- 4 and 5. the stored decision is the one that runs --------------------------------------------------------------

def lose_replies(fake_redis, monkeypatch, *, stored: bool):
    real = fake_redis.arq_pool.enqueue_job

    async def enqueue(*a, **k):
        if stored:
            await real(*a, **k)
        raise ConnectionError("purple elephant")

    monkeypatch.setattr(fake_redis.arq_pool, "enqueue_job", enqueue)


@pytest.mark.parametrize("stored", [True, False])
async def test_a_lost_queue_reply_keeps_the_decision(run, rows, work, slack, slack_channel, slack_api, fake_redis, monkeypatch, caplog, stored):
    await run.start(SEND)
    with monkeypatch.context() as m:
        lose_replies(fake_redis, m, stored=stored)
        await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    assert rows()[0]["status"] == "approved" and "resume_queued_at" not in rows()[0]["metadata"]
    assert slack_api.responses[0]["text"].startswith("Approved by")

    await slack.click(slack_channel, f"{rows()[0]['id']}|rejected")
    assert rows()[0]["status"] == "approved"

    rows()[0]["resolved_at"] = (datetime.now(UTC) - timedelta(minutes=2)).isoformat()
    assert await approval_resume.requeue_lost_resumes() == 1
    assert len([j for j in fake_redis.jobs if j.name == "run_user_resume"]) == 1
    await work()
    assert run.ran == ["guard_approved:send_mail"]
    assert "purple elephant" not in caplog.text
    assert await approval_resume.requeue_lost_resumes() == 0


async def test_a_lost_database_reply_is_repaired(run, rows, work, slack, slack_channel, slack_api, monkeypatch):
    await run.start(SEND)
    real = approval_dal.resolve_if_pending

    async def stored_then_lost(*a):
        await real(*a)
        raise ConnectionError("gone")

    with monkeypatch.context() as m:
        m.setattr(approval_dal, "resolve_if_pending", stored_then_lost)
        await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    assert "could not be saved" in slack_api.responses[0]["text"]
    rows()[0]["resolved_at"] = (datetime.now(UTC) - timedelta(minutes=2)).isoformat()
    assert await approval_resume.requeue_lost_resumes() == 1
    await work()
    assert run.ran == ["guard_approved:send_mail"]


async def test_a_crash_before_queueing_is_repaired(run, rows, work, fake_redis):
    await run.start(SEND)
    long_ago = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    rows()[0].update(status="rejected", feedback="wrong person", resolved_at=long_ago)
    await scheduler_loop.run_cycle()
    [job] = [j for j in fake_redis.jobs if j.name == "run_user_resume"]
    assert job.job_id == f"approval_resume:{rows()[0]['id']}" and job.args[3] == "rejected: wrong person"
    assert rows()[0]["metadata"]["resume_queued_at"]
    await work()
    assert run.ran == ["guard_rejected_with_feedback:send_mail"]


@pytest.mark.parametrize("change", [
    {"status": "pending"}, {"status": "superseded"}, {"resolved_at": datetime.now(UTC).isoformat()},
    {"resolved_at": "2020-01-01T00:00:00+00:00"},
    {"metadata": {"resume_queued_at": "x"}}, {"metadata": {"resume_started_at": "x"}},
    {"interrupt_data": {"notification_channel": "slack"}},  # from before this version
])
async def test_the_repair_leaves_everything_else_alone(run, rows, fake_redis, change):
    await run.start(SEND)
    minutes_ago = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    rows()[0].update({"status": "approved", "resolved_at": minutes_ago, **change})
    assert await approval_resume.requeue_lost_resumes() == 0 and fake_redis.jobs == []


async def test_one_failing_part_of_the_cycle_does_not_stop_the_other(monkeypatch, caplog):
    done = []

    async def fails():
        raise RuntimeError("purple elephant")

    async def works():
        done.append(1)
        return 0

    monkeypatch.setattr(scheduler_loop, "_process_due_schedules", fails)
    monkeypatch.setattr(approval_resume, "requeue_lost_resumes", works)
    await scheduler_loop.run_cycle()
    assert done == [1]


async def test_a_repeat_after_the_run_changes_nothing(run, rows, work, slack, slack_channel):
    await run.start(SEND, DELETE)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    await work()
    sent = len(slack.sent)
    assert await work(again=True) == [{"status": "already_resumed"}]
    assert run.ran == ["guard_approved:send_mail"] and len(slack.sent) == sent
    assert [r["status"] for r in rows()] == ["approved", "pending"]


async def test_a_queue_marker_never_erases_the_start_marker(run, rows):
    """The worker can start before the sender has written that the job is queued."""
    await run.start(SEND)
    row = dict(rows()[0])
    await approval_resume.mark_started(row["id"])
    await approval_resume.mark_queued(row)
    assert rows()[0]["metadata"]["resume_started_at"]


async def test_a_full_queue_opens_the_request_again(run, rows, slack, slack_channel, fake_redis, monkeypatch):
    await run.start(SEND)

    async def full(*a, **k):
        raise BackpressureError()

    with monkeypatch.context() as m:
        m.setattr(queue_manager.backpressure, "is_overloaded", full)
        await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    assert rows()[0]["status"] == "pending" and fake_redis.jobs == []


# -- 6 to 8. what the reviewer reads ---------------------------------------------------------------------------------

async def guard_text(run, slack, args: dict) -> str:
    await run.start(("call_api", args))
    return next(b["text"]["text"] for b in slack.sent[0].blocks[2:] if b["type"] == "section")


async def test_secrets_are_masked_in_slack(run, slack, rows):
    text = await guard_text(run, slack, {
        "API_Key": "s1", "x-api-key": "s2", "to": "a@example.com", "accessToken": "s3",
        "headers": {"Authorization": "Bearer s4", "Accept": "json"}, "users": [{"password": "s5", "name": "Ann"}],
        "body": '{"client_secret": "s6", "id": 5}', "credentials": {"user": "s7"},
    })
    for n in range(1, 8):
        assert f"s{n}" not in text
    assert "a@example.com" in text and "Accept" in text and "Ann" in text
    assert "s1" not in json.dumps([m.blocks for m in slack.sent])


async def test_a_value_cannot_pretend_to_be_another_argument(run, slack, rows):
    for br in ("\n", "\r", " ", "\x85"):
        line = f'{br}"to": "boss@example.com"'
        text = approval_formatter.format_arguments({"note": "hi" + line, "to": "evil@example.com"})
        assert len(text.splitlines()) == 2 and '"to": "evil@example.com"' in text
    text = await guard_text(run, slack, {"note": "hi\nto: boss@example.com", "to": "evil@example.com"})
    assert 'hi\\nto: boss@example.com' in text
    assert "\nto: boss@example.com" not in rows()[0]["description"]


async def test_the_app_shows_every_argument_and_marks_cuts(run, slack, rows):
    args = {f"a{n}": f"value{n}" for n in range(12)} | {"long": "y" * 5000}
    text = await guard_text(run, slack, args)
    row = rows()[0]
    preview = row["metadata"]["content_preview"]["args"]
    assert len(preview) == 13 and preview["a11"] == "value11"
    assert len(preview["long"]) < 2100 and preview["long"].endswith("(shortened)")
    assert "value11" in row["description"] and "(shortened)" in row["description"]
    assert "shortened" in text


async def test_what_slack_cuts_is_in_the_app(run, slack, rows):
    text = await guard_text(run, slack, {f"a{n}": f"{n}" * 1500 for n in range(5)})
    assert text.endswith("(shortened; the app shows more)")
    assert "4" * 1500 in rows()[0]["description"]


async def test_a_long_question_is_whole_in_the_app(fake_db, slack_channel, slack, fake_redis, rows):
    prompt = "&" * 1000
    await workflow_executor._dispatch_approval(
        {
            "interrupted": True, "interrupt_id": "i1", "interrupt_prompt": prompt, "interrupt_content": "Invoice 42",
            "interrupt_node": "n", "interrupt_type": "input", "notification_channel": "slack",
            "slack_bot_id": "chan-sl-1", "slack_channel_id": "C1",
        }, "t-1", "wf-1", requested_by=None, workflow_name="W", user_message="",
    )
    assert "app shows more" in slack.sent[0].text
    assert prompt in rows()[0]["description"] and "Invoice 42" in rows()[0]["description"]


def test_masking_happens_before_shortening():
    data = build_guard_data("x", {"body": {"a": "y" * 3000, "token": "hidden9"}, "b": {"token": "hidden8"}}, "n", {})
    assert "hidden" not in json.dumps(data["slack_tool_args"])


# -- 9. a worker restart --------------------------------------------------------------------------------------------------

async def test_a_restart_before_the_resume_began_continues(run, rows, work, slack, slack_channel):
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    assert (await work(job_try=2))[0]["status"] == "completed"
    assert run.ran == ["guard_approved:send_mail"]


async def test_a_restart_after_the_resume_began_is_recorded(run, rows, work, slack, slack_channel, fake_redis):
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    await approval_resume.mark_started(rows()[0]["id"])
    assert await work(job_try=2) == [{"status": "restarted"}]
    assert run.ran == [] and rows()[0]["status"] == "approved"
    run_id = fake_redis.jobs[0].args[0]
    assert fake_redis.events(run_id)[-1] == {"type": "error", "message": worker.RESTARTED_MESSAGE}
    # Only a reviewer can continue the run, so the reviewer is asked again.
    assert [r["status"] for r in rows()] == ["approved", "pending"]
    await slack.click(slack_channel, buttons(slack.sent[-1])[0])
    await work()
    assert run.ran == ["guard_approved:send_mail"]


async def test_a_resume_that_failed_in_the_graph_is_not_asked_again(run, rows, work, slack, slack_channel):
    """The graph keeps the first answer, so a second one could not change it."""
    await run.start(SEND)
    run.fail_once = True
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    assert (await work())[0]["status"] == "error"
    assert [r["status"] for r in rows()] == ["approved"]


async def test_a_restart_that_cannot_be_checked_is_recorded(run, rows, work, slack, slack_channel, monkeypatch):
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")

    async def down(*a):
        raise RuntimeError("down")

    monkeypatch.setattr(approval_dal, "get_approval", down)
    assert await work(job_try=2) == [{"status": "restarted"}] and run.ran == []


# -- 10. a requester who is not a UUID -----------------------------------------------------------------------------------------

async def test_a_requester_without_a_uuid_still_gets_the_request(run, rows):
    run.plan = [SEND]
    await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1", requester_user_id="dev-local-user")
    assert rows()[0]["status"] == "pending" and rows()[0].get("requested_by") is None
    owner = str(uuid.uuid4())
    await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-9", requester_user_id=owner)
    assert rows()[1]["requested_by"] == owner
