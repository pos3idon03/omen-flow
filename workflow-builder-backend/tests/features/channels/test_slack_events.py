"""Slack events: signature, filtering, dedup, queueing and the conversation in one thread."""

import json
import logging
import time
import uuid
from types import SimpleNamespace

import pytest

from app.dal import pending_route_selection_dal
from app.features.channels import channel_replier, event_dedup, slack_client
from app.features.channels.channel_secrets import get_secret
from app.features.queue import worker
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import channel_liaison_flow, interrupt_notify
from tests.conftest import sign_slack, telegram_update_ids

HINT = "Please reply in the thread under my question so I know which request you mean."


def pending_row(channel_id: str, sender_key: str, **extra) -> dict:
    return {
        "id": str(uuid.uuid4()), "channel_id": channel_id, "channel_type": "slack",
        "sender_key": sender_key, "state": "awaiting_confirm", "resolved": False,
        "payload": {"primary": {"id": "wf-1", "name": "Memo"}, "alternatives": []},
        "expires_at": "2999-01-01T00:00:00+00:00", **extra,
    }


@pytest.fixture
def pending_confirm(fake_db, slack_channel) -> dict:
    """U9 has an open question in another thread (4.0) of the same DM."""
    row = pending_row(slack_channel["id"], "D1:4.0:U9")
    fake_db.seed("pending_route_selections", row)
    return row


# -- the required cases ------------------------------------------------------------

async def test_mention_delivered_twice_starts_one_run(slack, fake_redis):
    await slack.event(type="app_mention", event_id="Ev1", channel="C1", ts="1.1", user="U9", text="<@UBOT> write a memo")
    await slack.event(type="message", event_id="Ev2", channel="C1", ts="1.1", user="U9", text="<@UBOT> write a memo")
    assert len(fake_redis.jobs) == 1
    assert fake_redis.jobs[0].args[2] == "write a memo"


async def test_unsigned_request_is_rejected(client, slack_channel, fake_redis):
    r = await client.post(f"/webhooks/slack/{slack_channel['event_key']}/events", json={"type": "url_verification", "challenge": "x"})
    assert r.status_code == 401


async def test_bare_answer_outside_the_thread_gets_a_hint(slack, pending_confirm, fake_redis):
    await slack.dm(ts="5.0", user="U9", text="YES")
    assert fake_redis.jobs == []
    assert slack.sent[-1].text == HINT


# -- signature and key ---------------------------------------------------------------

async def test_signed_url_verification_returns_the_challenge(slack):
    r = await slack.raw({"type": "url_verification", "challenge": "abc123"})
    assert r.status_code == 200
    assert r.json()["challenge"] == "abc123"


async def test_unknown_key_is_404(client, slack_channel):
    body = b"{}"
    r = await client.post("/webhooks/slack/nope/events", content=body, headers=sign_slack(body))
    assert r.status_code == 404


async def test_telegram_key_does_not_work_on_the_slack_route(client, telegram_channel, fake_redis):
    body = json.dumps({"type": "url_verification", "challenge": "x"}).encode()
    r = await client.post(
        f"/webhooks/slack/{telegram_channel['event_key']}/events", content=body,
        headers=sign_slack(body),
    )
    assert r.status_code == 404


async def test_slack_key_does_not_work_on_the_telegram_route(client, slack_channel, fake_redis):
    update = {"update_id": next(telegram_update_ids), "message": {"message_id": 7, "from": {"id": 42, "username": "a"}, "chat": {"id": 1001, "type": "private"}, "text": "hi"}}
    r = await client.post(f"/webhooks/telegram/{slack_channel['event_key']}", json=update)
    assert r.status_code == 200
    assert fake_redis.jobs == []


async def test_inactive_channel_is_404(slack, fake_db):
    fake_db.tables["trigger_channels"][0]["is_active"] = False
    assert (await slack.event(text="<@UBOT> hi")).status_code == 404


@pytest.mark.parametrize("headers_for", ["wrong_secret", "old", "missing", "tampered"])
async def test_bad_signature_is_401(client, slack_channel, fake_redis, headers_for):
    body = json.dumps({"type": "url_verification", "challenge": "x"}).encode()
    headers = {
        "wrong_secret": sign_slack(body, secret="other"),
        "old": sign_slack(body, timestamp=int(time.time()) - 3600),
        "missing": {},
        "tampered": sign_slack(b"{}"),
    }[headers_for]
    r = await client.post(f"/webhooks/slack/{slack_channel['event_key']}/events", content=body, headers=headers)
    assert r.status_code == 401
    assert fake_redis.jobs == []


async def test_unreadable_signing_secret_is_401(slack, fake_db):
    fake_db.tables["trigger_channels"][0]["config"]["signing_secret"] = "not-ciphertext"
    assert (await slack.raw({"type": "url_verification", "challenge": "x"})).status_code == 401


async def test_missing_signing_secret_is_401(slack, fake_db):
    del fake_db.tables["trigger_channels"][0]["config"]["signing_secret"]
    assert (await slack.raw({"type": "url_verification", "challenge": "x"})).status_code == 401


async def test_bad_json_after_a_valid_signature_is_400(client, slack_channel):
    body = b"{not json"
    r = await client.post(f"/webhooks/slack/{slack_channel['event_key']}/events", content=body, headers=sign_slack(body))
    assert r.status_code == 400


async def test_non_object_json_is_400(client, slack_channel):
    body = b"[1]"
    r = await client.post(f"/webhooks/slack/{slack_channel['event_key']}/events", content=body, headers=sign_slack(body))
    assert r.status_code == 400


async def test_oversized_body_is_refused_before_it_is_read(client, slack_channel):
    body = b"x" * (1024 * 1024 + 1)
    r = await client.post(f"/webhooks/slack/{slack_channel['event_key']}/events", content=body, headers=sign_slack(body))
    assert r.status_code == 413


async def test_oversized_body_without_content_length_is_refused(client, slack_channel):
    async def chunks():
        for _ in range(3):
            yield b"x" * (512 * 1024)

    r = await client.post(
        f"/webhooks/slack/{slack_channel['event_key']}/events", content=chunks(),
        headers=sign_slack(b"x"),
    )
    assert r.status_code == 413


async def test_verification_uses_the_raw_bytes(client, slack_channel, fake_redis):
    # Same JSON, different bytes (extra spaces): a signature over one is not valid for the other.
    signed = json.dumps({"type": "url_verification", "challenge": "x"}).encode()
    sent = signed.replace(b'", "', b'",   "')
    r = await client.post(f"/webhooks/slack/{slack_channel['event_key']}/events", content=sent, headers=sign_slack(signed))
    assert r.status_code == 401


# -- which events run ----------------------------------------------------------------

async def test_dm_message_is_queued_with_the_payload(slack, fake_redis, slack_channel):
    r = await slack.dm(ts="2.5", user="U9", text="hello &amp; &lt;bye&gt;")
    assert r.status_code == 200
    (job,) = fake_redis.jobs
    assert job.name == "run_routed_trigger"
    assert job.args[0] == slack_channel["id"]
    assert job.args[1] == "slack"
    assert job.args[2] == "hello & <bye>"
    assert job.args[4] == {
        "slack_channel": "D1", "thread_ts": "2.5", "ts": "2.5",
        "slack_user_id": "U9", "text": "hello & <bye>", "is_dm": True,
    }


async def test_mention_in_a_channel_is_queued_and_the_mention_removed(slack, fake_redis):
    await slack.event(type="app_mention", channel="C1", ts="3.3", text="<@UBOT> do <@UBOT|bot> it")
    (job,) = fake_redis.jobs
    assert job.args[2] == "do  it"
    assert job.args[4]["is_dm"] is False


async def test_mention_inside_a_thread_keeps_the_thread(slack, fake_redis):
    await slack.event(type="app_mention", channel="C1", ts="3.4", thread_ts="3.0", text="<@UBOT> more")
    assert fake_redis.jobs[0].args[4]["thread_ts"] == "3.0"


async def test_channel_message_without_mention_is_ignored(slack, fake_redis):
    await slack.event(type="message", channel="C1", ts="3.3", text="just chatting")
    assert fake_redis.jobs == []


async def test_empty_text_after_removing_the_mention_is_ignored(slack, fake_redis):
    await slack.event(type="app_mention", text="<@UBOT>")
    assert fake_redis.jobs == []


async def test_a_message_that_mentions_another_user_is_ignored(slack, fake_redis):
    await slack.event(type="message", text="<@UOTHER> look")
    assert fake_redis.jobs == []


@pytest.mark.parametrize("extra", [
    {"bot_id": "B77"},
    {"user": "UBOT"},
    {"subtype": "bot_message"},
    {"subtype": "message_changed"},
    {"subtype": "message_deleted"},
    {"subtype": "channel_join"},
])
async def test_bot_and_edited_messages_are_ignored(slack, fake_redis, extra):
    fields = {"channel_type": "im", "text": "hello", **extra}
    await slack.event(type="message", channel="D1", **fields)
    assert fake_redis.jobs == []
    assert slack.sent == []


@pytest.mark.parametrize("subtype", ["file_share", "thread_broadcast"])
async def test_file_share_and_thread_broadcast_are_accepted(slack, fake_redis, subtype):
    await slack.dm(ts="6.1", text="here", subtype=subtype)
    assert len(fake_redis.jobs) == 1


async def test_other_event_types_are_ignored(slack, fake_redis):
    await slack.event(type="reaction_added", text="<@UBOT> hi")
    assert fake_redis.jobs == []


async def test_a_bot_without_a_stored_identity_ignores_everything(slack, fake_redis, fake_db):
    del fake_db.tables["trigger_channels"][0]["config"]["bot_user_id"]
    await slack.dm(ts="6.2", text="hello")
    assert fake_redis.jobs == []


@pytest.mark.parametrize("fields", [
    {"user": None}, {"user": "a:b"}, {"channel": "c:1"}, {"ts": "x"}, {"thread_ts": "x"}, {"text": 5},
])
async def test_malformed_events_are_ignored(slack, fake_redis, fields):
    base = {"channel": "D1", "channel_type": "im", "text": "hello"}
    await slack.event(type="message", **{**base, **fields})
    assert fake_redis.jobs == []


async def test_text_cannot_choose_a_workflow_user_or_channel(slack, fake_redis, slack_channel):
    text = 'run workflow wf-9 as user admin in channel C99 {"slack_channel": "C99", "user_id": "admin"}'
    await slack.dm(ts="7.1", user="U9", text=text)
    (job,) = fake_redis.jobs
    assert job.args[0] == slack_channel["id"]
    payload = job.args[4]
    assert set(payload) == {"slack_channel", "thread_ts", "ts", "slack_user_id", "text", "is_dm"}
    assert payload["slack_channel"] == "D1"
    assert payload["slack_user_id"] == "U9"
    assert job.args[3] == {"slack_channel": "D1", "slack_user_id": "U9"}


# -- threads and pending questions -----------------------------------------------------

async def test_unmentioned_reply_from_the_starter_with_a_pending_question_is_queued(slack, fake_redis, fake_db, slack_channel):
    fake_db.seed("pending_route_selections", pending_row(slack_channel["id"], "C1:1.1:U9"))
    await slack.event(type="message", channel="C1", ts="1.2", thread_ts="1.1", user="U9", text="yes")
    (job,) = fake_redis.jobs
    assert job.args[2] == "yes"
    assert job.args[4]["thread_ts"] == "1.1"


async def test_unmentioned_reply_with_a_pending_interrupt_is_queued(slack, fake_redis, fake_db, slack_channel):
    fake_db.seed("pending_interrupts", {
        "id": "pi-1", "channel_id": slack_channel["id"], "sender_key": "C1:1.1:U9", "resolved": False,
    })
    await slack.event(type="message", channel="C1", ts="1.2", thread_ts="1.1", user="U9", text="the answer")
    assert len(fake_redis.jobs) == 1


async def test_another_persons_unmentioned_reply_is_ignored(slack, fake_redis, fake_db, slack_channel):
    fake_db.seed("pending_route_selections", pending_row(slack_channel["id"], "C1:1.1:U9"))
    await slack.event(type="message", channel="C1", ts="1.2", thread_ts="1.1", user="U8", text="yes")
    assert fake_redis.jobs == []


async def test_unmentioned_reply_without_any_pending_question_is_ignored(slack, fake_redis):
    await slack.event(type="message", channel="C1", ts="1.2", thread_ts="1.1", user="U9", text="yes")
    assert fake_redis.jobs == []


async def test_resolved_or_expired_pending_questions_do_not_count(slack, fake_redis, fake_db, slack_channel):
    fake_db.seed(
        "pending_route_selections",
        pending_row(slack_channel["id"], "C1:1.1:U9", resolved=True),
        pending_row(slack_channel["id"], "C1:2.1:U9", expires_at="2000-01-01T00:00:00+00:00"),
    )
    await slack.event(type="message", channel="C1", ts="1.2", thread_ts="1.1", user="U9", text="yes")
    await slack.event(type="message", channel="C1", ts="2.2", thread_ts="2.1", user="U9", text="yes")
    assert fake_redis.jobs == []


async def test_the_same_person_in_two_threads_has_two_pending_questions(slack, fake_redis, fake_db, slack_channel):
    fake_db.seed(
        "pending_route_selections",
        pending_row(slack_channel["id"], "C1:1.1:U9"),
        pending_row(slack_channel["id"], "C1:2.1:U9"),
    )
    [first] = await pending_route_selection_dal.list_active_for_sender(slack_channel["id"], "C1:1.1:U9")
    [second] = await pending_route_selection_dal.list_active_for_sender(slack_channel["id"], "C1:2.1:U9")
    assert first["id"] != second["id"]
    await slack.event(type="message", channel="C1", ts="2.2", thread_ts="2.1", user="U9", text="yes")
    await slack.event(type="message", channel="C1", ts="3.2", thread_ts="3.1", user="U9", text="yes")
    assert [j.args[4]["thread_ts"] for j in fake_redis.jobs] == ["2.1"]


async def test_a_pending_question_of_another_bot_does_not_count(slack, fake_redis, fake_db):
    fake_db.seed("pending_route_selections", pending_row("some-other-channel-row", "C1:1.1:U9"))
    await slack.event(type="message", channel="C1", ts="1.2", thread_ts="1.1", user="U9", text="yes")
    assert fake_redis.jobs == []


async def test_dm_reply_in_a_thread_is_queued_without_a_pending_question(slack, fake_redis):
    await slack.dm(ts="8.2", text="more detail", thread_ts="8.1")
    assert fake_redis.jobs[0].args[4]["thread_ts"] == "8.1"


@pytest.mark.parametrize("word", ["yes", "Y", "ok", "ACCEPT", "sure", "go", "No", "n", "reject", "cancel", "1", "2", "3",
                                  "approved", "true", "rejected", "yes!"])
async def test_every_bare_answer_gets_the_hint(slack, fake_redis, word):
    await slack.dm(ts="5.1", text=word)
    assert fake_redis.jobs == []
    assert slack.sent[-1].text == HINT
    assert not hasattr(slack.sent[-1], "thread_ts")  # a top-level DM, not threaded under "YES"


@pytest.mark.parametrize("text", ["yes please", "4", "no problem"])
async def test_other_dms_are_not_hinted(slack, fake_redis, text):
    await slack.dm(ts="5.1", text=text)
    assert len(fake_redis.jobs) == 1
    assert slack.sent == []


async def test_a_bare_answer_inside_a_thread_is_queued_not_hinted(slack, fake_redis):
    await slack.dm(ts="5.3", text="yes", thread_ts="5.0")
    assert len(fake_redis.jobs) == 1
    assert slack.sent == []


async def test_the_hint_is_sent_once_for_a_redelivered_event(slack, fake_redis):
    await slack.dm(ts="5.4", text="yes")
    await slack.dm(ts="5.4", text="yes")
    assert len(slack.sent) == 1


async def test_a_failing_hint_does_not_fail_the_request(slack, slack_api, monkeypatch):
    async def boom(*a, **k):
        raise slack_client.SlackError("channel_not_found")

    monkeypatch.setattr(slack_client, "post_message", boom)
    assert (await slack.dm(ts="5.5", text="yes")).status_code == 200


# -- dedup and queue failures ------------------------------------------------------------

async def test_a_retry_with_the_same_ts_queues_nothing(slack, fake_redis):
    await slack.dm(ts="9.1", text="hello")
    r = await slack.dm(ts="9.1", text="hello")
    assert r.status_code == 200
    assert len(fake_redis.jobs) == 1


async def test_the_same_ts_in_two_bots_is_not_a_duplicate(slack, fake_redis, fake_db, slack_channel):
    await slack.dm(ts="9.2", text="hello")
    assert await event_dedup.claim("slack:other-row:D1:9.2") is True
    assert len(fake_redis.jobs) == 1


async def test_dedup_key_is_per_channel_row_and_message(slack, fake_redis, slack_channel):
    await slack.dm(ts="9.3", text="hello")
    keys = [k for k in fake_redis.redis.store if k.endswith(f"slack:{slack_channel['id']}:D1:9.3")]
    assert len(keys) == 1
    assert fake_redis.redis.expiry[keys[0]] > time.time()


async def test_queue_failure_releases_the_key_and_returns_503(slack, fake_redis, monkeypatch):
    real = fake_redis.arq_pool.enqueue_job

    async def boom(*a, **k):
        raise RuntimeError("redis down")

    monkeypatch.setattr(fake_redis.arq_pool, "enqueue_job", boom)
    r = await slack.dm(ts="9.4", text="hello")
    assert r.status_code == 503
    monkeypatch.setattr(fake_redis.arq_pool, "enqueue_job", real)
    r = await slack.dm(ts="9.4", text="hello")
    assert r.status_code == 200
    assert len(fake_redis.jobs) == 1


async def test_an_event_is_no_duplicate_while_nobody_knows_that_it_is_queued(slack, fake_redis, monkeypatch):
    """Redis is away, so the claim of the first try cannot be released either."""
    async def away(*a, **k):
        raise ConnectionError("away")

    with monkeypatch.context() as patch:
        patch.setattr(fake_redis.arq_pool, "enqueue_job", away)
        patch.setattr(event_dedup, "release", away)
        assert (await slack.dm(ts="9.45", text="hello")).status_code == 503
    assert (await slack.dm(ts="9.45", text="hello")).status_code == 503 and fake_redis.jobs == []


async def test_a_successful_queue_keeps_the_key(slack, fake_redis):
    await slack.dm(ts="9.5", text="hello")
    assert any(k.endswith(":D1:9.5") for k in fake_redis.redis.store)


async def test_redis_down_is_503(slack, monkeypatch):
    monkeypatch.setattr(redis_manager, "_redis", None)
    assert (await slack.dm(ts="9.6", text="hello")).status_code == 503


async def test_redis_error_on_claim_is_503(slack, fake_redis, monkeypatch):
    async def boom(*a, **k):
        raise ConnectionError("down")

    monkeypatch.setattr(fake_redis.redis, "set", boom)
    assert (await slack.dm(ts="9.7", text="hello")).status_code == 503


async def test_backpressure_is_503_and_releases_the_key(slack, fake_redis, monkeypatch):
    from app.features.queue import backpressure

    async def overloaded():
        return True

    monkeypatch.setattr(backpressure, "is_overloaded", overloaded)
    assert (await slack.dm(ts="9.8", text="hello")).status_code == 503
    assert fake_redis.redis.store == {}


async def test_claim_and_release(fake_redis):
    assert await event_dedup.claim("k") is True
    assert await event_dedup.claim("k") is False
    await event_dedup.release("k")
    assert await event_dedup.claim("k") is True


# -- logs ---------------------------------------------------------------------------------

async def test_nothing_secret_or_private_is_logged(slack, fake_redis, caplog, slack_channel):
    caplog.set_level(logging.DEBUG)
    await slack.dm(ts="1.9", text="my private words")
    await slack.dm(ts="1.9", text="my private words")
    await slack.dm(ts="1.8", text="yes")
    out = caplog.text
    for secret in ("my private words", "xoxb-test-token", "slack-signing-secret", slack_channel["event_key"]):
        assert secret not in out


# -- the conversation: suggest, confirm, run, reply ----------------------------------------------

@pytest.fixture
def routed(monkeypatch, no_decision_model):
    """One candidate workflow, the liaison model proposes it, and a run that answers ``Memo done``."""
    ran: list = []

    async def candidates(channel_type, allowed):
        return [{"id": "wf-1", "name": "Memo", "description": "Writes memos"}]

    async def liaison(**kwargs):
        return SimpleNamespace()

    def matches(workflows, result):
        return {"id": "wf-1", "name": "Memo", "description": "Writes memos"}, []

    async def execute(workflow_id, service, payload, **kwargs):
        ran.append((workflow_id, service, payload, kwargs))
        return {"response": "Memo done", "steps_executed": 1}

    monkeypatch.setattr(channel_liaison_flow, "fetch_candidate_workflows", candidates)
    monkeypatch.setattr(channel_liaison_flow, "to_liaison_refs", lambda w: w)
    monkeypatch.setattr(channel_liaison_flow, "route_with_liaison_llm", liaison)
    monkeypatch.setattr(channel_liaison_flow, "liaison_result_to_matches", matches)
    monkeypatch.setattr(channel_liaison_flow.workflow_executor, "execute_from_trigger", execute)
    return ran


async def work(fake_redis, done: int) -> None:
    """Run the jobs queued so far, from index ``done``, like the arq worker."""
    for job in fake_redis.jobs[done:]:
        await worker.run_routed_trigger({}, *job.args)


async def test_dm_goes_through_suggest_confirm_run_and_reply_in_one_thread(slack, slack_api, fake_redis, routed):
    await slack.dm(ts="10.1", text="write a memo")
    await work(fake_redis, 0)
    assert "Suggested workflow: Memo" in slack.sent[-1].text
    assert slack.sent[-1].thread_ts == "10.1"
    assert slack.sent[-1].channel == "D1"
    assert routed == []

    await slack.dm(ts="10.2", text="yes", thread_ts="10.1")
    await work(fake_redis, 1)
    assert slack.sent[-1].text == "Memo done"
    assert slack.sent[-1].thread_ts == "10.1"
    (workflow_id, service, payload, kwargs) = routed[0]
    assert (workflow_id, service) == ("wf-1", "slack")
    assert payload["slack_channel"] == "D1" and payload["thread_ts"] == "10.1"
    assert kwargs["requester_user_id"] is None
    assert kwargs["channel_meta"] == {"_channel_id": "chan-sl-1", "_channel_type": "slack"}


async def test_channel_mention_flow_replies_in_the_thread_under_the_mention(slack, fake_redis, routed):
    await slack.event(type="app_mention", channel="C1", ts="11.1", text="<@UBOT> write a memo")
    await work(fake_redis, 0)
    assert slack.sent[-1].thread_ts == "11.1"
    # The answer needs no mention: the starter has a pending question in that thread.
    await slack.event(type="message", channel="C1", ts="11.2", thread_ts="11.1", text="yes")
    assert len(fake_redis.jobs) == 2
    await work(fake_redis, 1)
    assert slack.sent[-1].text == "Memo done"
    assert slack.sent[-1].thread_ts == "11.1"


async def test_a_failed_reply_does_not_crash_or_rerun_the_workflow(slack, slack_api, fake_redis, routed, monkeypatch, caplog):
    await slack.dm(ts="12.1", text="write a memo")
    await work(fake_redis, 0)

    async def refuse(*a, **k):
        raise slack_client.SlackError("is_archived")

    monkeypatch.setattr(slack_client, "post_message", refuse)
    caplog.set_level(logging.INFO)
    await slack.dm(ts="12.2", text="yes", thread_ts="12.1")
    result = await worker.run_routed_trigger({}, *fake_redis.jobs[1].args)
    assert result["status"] == "routed"
    assert len(routed) == 1
    assert "is_archived" in caplog.text


async def test_a_second_run_of_the_same_job_runs_nothing_twice(slack, fake_redis, routed):
    await slack.dm(ts="12.5", text="write a memo")
    await work(fake_redis, 0)
    await slack.dm(ts="12.6", text="yes", thread_ts="12.5")
    await worker.run_routed_trigger({}, *fake_redis.jobs[1].args)
    await worker.run_routed_trigger({}, *fake_redis.jobs[1].args)
    assert len(routed) == 1


# -- replier and pending interrupts ------------------------------------------------------------------

async def test_reply_goes_to_the_original_thread(slack_channel, slack_api):
    payload = {"slack_channel": "C1", "thread_ts": "1.0", "ts": "1.5", "slack_user_id": "U9", "text": "x", "is_dm": False}
    ok = await channel_replier.send_channel_message(slack_channel, "slack", "hello", payload)
    assert ok is True
    assert slack_api.posts == [{"channel": "C1", "text": "hello", "thread_ts": "1.0"}]
    assert slack_api.requests[0].headers["authorization"] == "Bearer xoxb-test-token"


async def test_reply_failure_is_logged_with_the_code_only(slack_channel, slack_api, caplog, monkeypatch):
    async def refuse(*a, **k):
        raise slack_client.SlackError("channel_not_found")

    monkeypatch.setattr(slack_client, "post_message", refuse)
    caplog.set_level(logging.INFO)
    payload = {"slack_channel": "C1", "thread_ts": "1.0", "ts": "1.0", "slack_user_id": "U9", "text": "x", "is_dm": False}
    ok = await channel_replier.send_channel_message(slack_channel, "slack", "hello", payload)
    assert ok is False
    assert "channel_not_found" in caplog.text
    assert "xoxb-test-token" not in caplog.text


async def test_reply_without_a_payload_or_a_token_is_false(slack_channel, slack_api):
    assert await channel_replier.send_channel_message(slack_channel, "slack", "hi", None) is False
    bare = {**slack_channel, "config": {}}
    payload = {"slack_channel": "C1", "thread_ts": "1.0"}
    assert await channel_replier.send_channel_message(bare, "slack", "hi", payload) is False
    assert slack_api.posts == []


def test_slack_sender_key():
    p = {"slack_channel": "C1", "thread_ts": "1.0", "slack_user_id": "U9"}
    assert channel_replier.extract_sender_key("slack", p) == "C1:1.0:U9"
    assert channel_replier.extract_sender_key("slack", {"slack_channel": "C1"}) == ""


async def test_a_trigger_interrupt_in_a_slack_run_asks_in_the_thread_and_stores_a_pending_interrupt(
    slack_channel, slack_api, fake_db,
):
    payload = {"slack_channel": "C1", "thread_ts": "1.0", "ts": "1.0", "slack_user_id": "U9", "text": "x", "is_dm": False}
    result = {
        "interrupted": True, "interrupt_prompt": "Approve the memo?", "interrupt_node": "human",
        "thread_id": "t-1", "notification_channel": "chat",
    }
    await interrupt_notify.store_and_notify_trigger_interrupt(
        slack_channel, slack_channel["id"], "slack", "C1:1.0:U9", "wf-1", result, payload,
    )
    (row,) = fake_db.tables["pending_interrupts"]
    assert row["sender_key"] == "C1:1.0:U9" and row["channel_id"] == slack_channel["id"]
    assert slack_api.posts == [{"channel": "C1", "text": "Approve the memo?", "thread_ts": "1.0"}]


def test_secret_reads_go_through_get_secret(slack_channel):
    assert get_secret(slack_channel, "signing_secret") == "slack-signing-secret"
