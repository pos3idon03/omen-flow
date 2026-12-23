"""A human step can say how long its request may wait. After that the system rejects it, and the run goes on as after any no."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.dal import approval_dal
from app.features.approvals import approval_expiry, approval_manager
from app.features.queue import queue_manager
from app.features.scheduler import scheduler_loop
from app.features.workflow import reviewer_questions
from app.features.workflow.run_event_stream import owner_of, request_cancellation
from app.utils.errors import BackpressureError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_an_approval_decides import (  # noqa: F401
    READ,
    agent,
    node,
    said_to,
    shown_as_it_is,
    workflow,
)
from tests.features.approvals.test_nobody_asked import down, statuses
from tests.features.approvals.test_slack_approvals import (  # noqa: F401
    NODE,
    WF,
    approval_row,
    importable,
    save_everywhere,
    saved,
    slack_interrupt,
)

YEAR = 525_600
COMMENT = "No answer in time"
EXPIRED = "This request has expired, because nobody answered it in time."
IN_SLACK = {"notification_channel": "slack", "slack_bot_id": "chan-sl-1", "slack_channel_id": "C1"}
PERSON = "00000000-0000-0000-0000-000000000001"


def in_minutes(minutes: float) -> str:
    return (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat()


def review(channel: str = "approvals_page", **config) -> dict:
    """A draft, a reviewer, and the writer again after a no."""
    boss = node("h", "human", "Boss", **{**IN_SLACK, "notification_channel": channel, **config})
    return workflow([agent("w", "Writer", READ), boss], ("w", "h"), ("h", "w", "rejected"), ("h", "e", "approved"))


@pytest.fixture
def ask(flow, team, rows):
    """Run the workflow until its reviewer is asked. Returns the stored request."""
    async def go(**config) -> dict:
        await flow.compile(review(**config))
        team.says("The draft", "Better.")
        assert (await flow.start())["interrupted"]
        return rows("pending")[-1]

    return go


@pytest.fixture
def seed(fake_db, fake_redis):
    """A request that is stored without a run."""
    def add(minutes: float | None = -1, **fields) -> dict:
        row = approval_row(thread_id=str(uuid.uuid4()), expires_at=None if minutes is None else in_minutes(minutes), **fields)
        fake_db.seed("approvals", row)
        return row

    return add


@pytest.fixture
def by_id(rows):
    return lambda row: next(r for r in rows() if r["id"] == row["id"])


def make_due(row: dict) -> None:
    row["expires_at"] = in_minutes(-1)


# -- the deadline -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("channel", ["approvals_page", "slack"])
@pytest.mark.parametrize("minutes", [1, 90, YEAR])
async def test_the_step_says_how_long_it_waits(ask, client, channel, minutes):
    row = await ask(channel=channel, expires_after_minutes=minutes)
    waits = datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(row["created_at"])
    assert waits == timedelta(minutes=minutes)
    [shown] = (await client.get("/approvals/categorised")).json()["to_give"]
    assert shown["expires_at"] == row["expires_at"]


@pytest.mark.parametrize("config", [
    {}, *({"expires_after_minutes": bad} for bad in (None, "", 0, -5, "60", "soon", 1.5, True, YEAR + 1, 10**30, [5], {"a": 1})),
])
async def test_without_a_usable_period_it_never_expires(ask, client, rows, config):
    row = await ask(**config)
    assert row.get("expires_at") is None
    assert (await client.get("/approvals/categorised")).json()["to_give"][0]["expires_at"] is None
    await scheduler_loop.expire_cycle()
    assert statuses(rows) == ["pending"]


async def test_a_question_for_the_sender_never_expires(flow, team, rows):
    boss = node("h", "human", "Boss", notification_channel="chat", expires_after_minutes=5)
    await flow.compile(workflow([agent("w", "Writer", READ), boss], ("w", "h"), ("h", "e")))
    team.says("The draft")
    assert (await flow.start())["interrupted"] and rows() == []


async def test_the_tool_of_an_agent_never_expires(chat, team, rows, fake_db):  # noqa: F811
    config = fake_db.rows("standalone_agents")[0]["config"]
    for block in config["skill_approval_configs"].values():
        block["expires_after_minutes"] = 5
    team.says(asks(call("send_mail", "c1", to="a@example.com")))
    await chat()
    [row] = rows()
    assert row.get("expires_at") is None


async def test_asked_again_it_has_the_whole_period_again(ask, flow, rows, work, monkeypatch):
    first = await ask(expires_after_minutes=60)
    first["expires_at"] = in_minutes(1)
    await flow.announce()
    assert len(rows()) == 1 and first["expires_at"] < in_minutes(2), "the same request keeps its deadline"

    await approval_manager.resolve_approval(first["id"], "approved", None)
    with monkeypatch.context() as patch:
        patch.setattr(flow.compiled, "astream_events", down, raising=False)
        patch.setattr(flow.compiled, "astream", down, raising=False)
        await work()
    [again] = rows("pending")
    assert again["id"] != first["id"] and again["expires_at"] > in_minutes(59)


# -- saving -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [0, -5, "60", 1.5, True, YEAR + 1, [5]])
async def test_a_period_that_makes_no_sense_is_not_saved(client, saved, bad):  # noqa: F811
    before = str(saved.tables)
    assert await save_everywhere(client, {"expires_after_minutes": bad}) == [400] * 6
    assert str(saved.tables) == before
    refused = await client.put(f"/workflows/{WF}/nodes/{NODE}", json={"config": {"expires_after_minutes": bad}})
    assert "from 1 to 525600" in refused.json()["detail"]


@pytest.mark.parametrize("good", [1, YEAR, None, ""])
async def test_a_period_or_none_is_saved(client, saved, good):  # noqa: F811
    assert await save_everywhere(client, {"expires_after_minutes": good}) == [201, 200, 201, 200, 200, 200]


# -- the end of the period ----------------------------------------------------------------------------------------------

async def test_a_due_request_is_rejected_and_the_run_goes_on(ask, rows, work, team, client):
    row = await ask(expires_after_minutes=60)
    make_due(row)
    await scheduler_loop.expire_cycle()
    assert (row["status"], row["feedback"], row.get("resolved_by")) == ("rejected", COMMENT, None)
    assert row["resolved_at"] and row["metadata"]["resolved_via"] == "expired"

    [result] = await work()
    assert result["status"] == "interrupted" and "rejected: No answer in time" in said_to(team, 1)
    assert statuses(rows) == ["rejected", "pending"] and rows("pending")[0]["expires_at"] > in_minutes(59)


async def expire(rows) -> None:
    make_due(rows("pending")[0])
    await scheduler_loop.expire_cycle()


async def test_a_loop_that_nobody_watches_stops_and_waits_for_a_person(ask, rows, work, team):
    await ask(expires_after_minutes=60)
    team.says(*["Again."] * 6)
    for _ in range(3):
        assert rows("pending")[0]["expires_at"]
        await expire(rows)
        await work()
    [last] = rows("pending")
    assert statuses(rows) == ["rejected"] * 3 + ["pending"] and last.get("expires_at") is None
    await scheduler_loop.expire_cycle()
    assert last["status"] == "pending"

    await approval_manager.resolve_approval(last["id"], "rejected", PERSON, resolved_via="app")
    await work()
    assert rows("pending")[0]["expires_at"], "somebody is there again"


async def test_the_answer_of_a_person_begins_the_count_again(ask, rows, work, team):
    await ask(expires_after_minutes=60)
    team.says(*["Again."] * 6)
    for who in ("nobody", "nobody", "person", "nobody", "nobody"):
        if who == "nobody":
            await expire(rows)
        else:
            await approval_manager.resolve_approval(rows("pending")[0]["id"], "rejected", PERSON, resolved_via="app")
        await work()
        assert rows("pending")[0]["expires_at"]
    await expire(rows)
    await work()
    assert rows("pending")[0].get("expires_at") is None


async def test_expiries_of_an_earlier_request_do_not_count(ask, flow, rows, work, team):
    await ask(expires_after_minutes=60)
    team.says(*["Again."] * 6)
    for _ in range(3):
        await expire(rows)
        await work()
    await approval_manager.resolve_approval(rows("pending")[0]["id"], "approved", PERSON)
    await work()
    for row in rows():
        row["metadata"]["resolved_via"] = "expired"  # also when nobody had been there at the end
    assert (await flow.start())["interrupted"] and rows("pending")[0]["expires_at"]


async def test_one_that_cannot_be_delivered_is_not_asked_without_an_end(ask, flow, rows, work, monkeypatch):
    await ask(expires_after_minutes=60)
    monkeypatch.setattr(flow.compiled, "astream_events", down, raising=False)
    monkeypatch.setattr(flow.compiled, "astream", down, raising=False)
    for _ in range(3):
        await expire(rows)
        await work()
    [last] = rows("pending")
    assert len(rows()) == 4 and last.get("expires_at") is None


async def test_what_is_not_due_or_has_no_deadline_or_is_over_stays(seed, rows, fake_redis):
    seed(1), seed(None), seed(-1, status="approved"), seed(-1, status="superseded")
    await scheduler_loop.expire_cycle()
    assert statuses(rows) == ["pending", "pending", "approved", "superseded"] and fake_redis.jobs == []


async def test_the_answer_of_a_person_at_the_same_moment_wins(seed, by_id, fake_redis, monkeypatch):
    row, real = seed(), approval_dal.resolve_if_pending

    async def person_first(approval_id, updates):
        monkeypatch.setattr(approval_dal, "resolve_if_pending", real)
        await approval_manager.resolve_approval(approval_id, "rejected", PERSON, resolved_via="app")
        return await real(approval_id, updates)

    monkeypatch.setattr(approval_dal, "resolve_if_pending", person_first)
    await scheduler_loop.expire_cycle()
    found = by_id(row)
    assert (found["status"], found["resolved_by"], found["metadata"]["resolved_via"]) == ("rejected", PERSON, "app")
    assert not found.get("feedback") and [job.args[3] for job in fake_redis.jobs] == ["rejected"]


async def test_two_schedulers_reject_it_once(seed, by_id, fake_redis):
    row = seed()
    await asyncio.gather(scheduler_loop.expire_cycle(), scheduler_loop.expire_cycle())
    assert by_id(row)["status"] == "rejected" and len(fake_redis.jobs) == 1


async def test_a_stopped_run_is_not_started_by_it(ask, flow, rows, fake_redis):
    row = await ask(expires_after_minutes=60)
    make_due(row)
    await request_cancellation(await owner_of(flow.thread_id))
    await scheduler_loop.expire_cycle()
    assert "rejected" not in statuses(rows) and fake_redis.jobs == []


async def test_when_it_cannot_be_queued_the_next_pass_tries_again(seed, by_id, fake_redis, monkeypatch):
    row = seed()

    async def refuses(**kwargs):
        raise BackpressureError()

    with monkeypatch.context() as patch:
        patch.setattr(queue_manager, "enqueue_user_resume", refuses)
        await scheduler_loop.expire_cycle()
    found = by_id(row)
    assert found["status"] == "pending" and "resolved_via" not in found["metadata"] and not found["feedback"]
    await scheduler_loop.expire_cycle()
    assert by_id(row)["status"] == "rejected" and len(fake_redis.jobs) == 1


async def test_a_full_queue_ends_the_pass_before_the_next_batch(seed, rows, monkeypatch):
    monkeypatch.setattr(approval_expiry, "BATCH", 2)
    for _ in range(3):
        seed()
    full, touched, real = [False, True], [], approval_dal.resolve_if_pending

    async def overloaded():
        return full.pop(0) if full else False

    async def write(approval_id, updates):
        touched.append(approval_id)
        return await real(approval_id, updates)

    async def not_looked_at_twice(**kwargs):
        return None

    monkeypatch.setattr(approval_dal, "resolve_if_pending", write)
    monkeypatch.setattr(queue_manager, "enqueue_user_resume", not_looked_at_twice)
    monkeypatch.setattr(queue_manager.backpressure, "is_overloaded", overloaded)
    await scheduler_loop.expire_cycle()
    assert len(touched) == 2 and statuses(rows).count("pending") == 1
    await scheduler_loop.expire_cycle()
    assert statuses(rows) == ["rejected"] * 3


@pytest.mark.parametrize("error", [BackpressureError(), RuntimeError("purple elephant")])
async def test_those_that_fail_stop_no_other(seed, by_id, monkeypatch, caplog, error):
    """Also not when they fill a whole batch, as the oldest ones are always looked at first."""
    monkeypatch.setattr(approval_expiry, "BATCH", 2)
    broken = [seed(-10 - n) for n in range(3)]
    fine = [seed(-1) for _ in range(3)]
    real = queue_manager.enqueue_user_resume

    async def enqueue(**kwargs):
        if kwargs["approval_id"] in {row["id"] for row in broken}:
            raise error
        return await real(**kwargs)

    monkeypatch.setattr(queue_manager, "enqueue_user_resume", enqueue)
    await scheduler_loop.expire_cycle()
    assert {by_id(row)["status"] for row in broken} == {"pending"}
    assert {by_id(row)["status"] for row in fine} == {"rejected"}
    assert broken[0]["id"] in caplog.text and "purple elephant" not in caplog.text


async def test_a_database_that_is_down_ends_no_task(fake_redis, monkeypatch, caplog):
    monkeypatch.setattr(approval_dal, "list_due", down)
    await scheduler_loop.expire_cycle()
    assert "ConnectionError" in caplog.text


async def test_a_slow_repair_does_not_hold_it_up(monkeypatch):
    passes = []

    async def slow_repair():
        await asyncio.Event().wait()

    async def expire():
        passes.append(1)

    monkeypatch.setattr(scheduler_loop, "POLL_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(scheduler_loop, "repair_cycle", slow_repair)
    monkeypatch.setattr(scheduler_loop, "expire_cycle", expire)
    tasks = scheduler_loop.start()
    await asyncio.sleep(0.2)
    await scheduler_loop.stop(tasks)
    assert len(passes) > 2


# -- who comes too late -------------------------------------------------------------------------------------------------

async def test_a_late_click_in_slack_reads_that_it_expired(seed, slack, slack_channel, slack_api, by_id, fake_redis):
    row = seed()
    await scheduler_loop.expire_cycle()
    await slack.click(slack_channel, f"{row['id']}|approved")
    assert slack_api.responses == [{"text": EXPIRED, "replace_original": "true"}]
    assert by_id(row)["status"] == "rejected" and len(fake_redis.jobs) == 1


async def test_a_late_answer_in_the_app_too(seed, client):
    row = seed()
    await scheduler_loop.expire_cycle()
    response = await client.post(f"/approvals/{row['id']}/resolve", json={"decision": "approved"})
    assert response.status_code == 409 and EXPIRED in response.text and "no_question_waiting" in response.text


@pytest.mark.parametrize("stamp", [
    lambda at: at.isoformat(), lambda at: at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    lambda at: at.astimezone(timezone(timedelta(hours=9))).isoformat(),
])
async def test_after_the_deadline_nobody_can_approve_any_more(seed, by_id, client, fake_redis, stamp):
    """The scheduler may not have come to it yet."""
    late, in_time = seed(), seed()
    by_id(late)["expires_at"] = stamp(datetime.now(UTC) - timedelta(minutes=1))
    by_id(in_time)["expires_at"] = stamp(datetime.now(UTC) + timedelta(minutes=1))
    response = await client.post(f"/approvals/{late['id']}/resolve", json={"decision": "approved"})
    assert response.status_code == 409
    assert response.json() == {"detail": EXPIRED, "code": "no_question_waiting"}
    assert by_id(late)["status"] == "pending" and fake_redis.jobs == []
    assert (await client.post(f"/approvals/{in_time['id']}/resolve", json={"decision": "approved"})).status_code == 200
    by_id(late)["expires_at"] = in_minutes(-1)  # Postgres compares times, the fake database texts
    await scheduler_loop.expire_cycle()
    assert by_id(late)["metadata"]["resolved_via"] == "expired"


async def test_after_the_deadline_a_person_can_still_reject(seed, by_id, client):
    row = seed()
    response = await client.post(f"/approvals/{row['id']}/resolve", json={"decision": "rejected", "feedback": "Too old"})
    assert response.status_code == 200
    assert (by_id(row)["feedback"], by_id(row)["metadata"]["resolved_via"]) == ("Too old", "app")


async def test_a_late_click_before_the_scheduler_takes_the_buttons_away(seed, slack, slack_channel, slack_api, by_id):
    row = seed()
    await slack.click(slack_channel, f"{row['id']}|approved")
    assert slack_api.responses == [{"text": EXPIRED, "replace_original": "true"}] and by_id(row)["status"] == "pending"


# -- what Slack says about it -------------------------------------------------------------------------------------------

async def test_the_message_in_slack_says_when_it_expires(ask, slack, rows):
    row = await ask(channel="slack", expires_after_minutes=60)
    at = datetime.fromisoformat(row["expires_at"])
    line = (
        f"Expires <!date^{int(at.timestamp())}^{{date_short}} at {{time}}|{at:%Y-%m-%d %H:%M} UTC>. "
        "Without an answer it counts as rejected."
    )
    assert [b["text"]["text"] for b in slack.sent[0].blocks if b["type"] == "section"][-1] == line


async def test_the_deadline_takes_no_room_from_what_is_approved(fake_db, slack, slack_channel, fake_redis):
    """A text that just fits is still whole, and can still be approved there."""
    for period in ({}, {"expires_after_minutes": 60}):
        await reviewer_questions.dispatch_approval(
            slack_interrupt(interrupt_prompt="p" * 2900, interrupt_content="c" * 2900, **period), str(uuid.uuid4()), "wf-1",
            requested_by=None, workflow_name="Invoices", user_message="go",
        )
    without, with_it = (message.blocks for message in slack.sent)
    assert "Expires" not in str(without) and "Expires" in str(with_it)
    assert [b for b in with_it if "Expires" not in str(b)][:4] == without[:4]
    assert [e["action_id"] for e in with_it[-1]["elements"]] == ["workflow_approve", "workflow_reject"]
