"""Restarts, timeouts, private logs, atomic claims, limits and escaping for channel jobs."""

import asyncio
import logging
import time
from types import SimpleNamespace

import pytest

from app.dal import pending_interrupt_dal, pending_route_selection_dal
from app.features.channels import channel_replier, event_dedup, slack_client
from app.features.queue import rate_limiter, worker
from app.features.workflow import channel_liaison_flow, interrupt_notify, pause_gate, routing_agent
from app.graph.nodes import human_node
from tests.features.channels.test_slack_events import pending_confirm, pending_row, routed, work  # noqa: F401
from tests.conftest import telegram_headers, telegram_update_ids

RESTARTED = "I was restarted while working on this, so it may not have finished. Please check what was done before you ask again."
TOO_LONG = "That took too long, so I stopped. Please check what was done before you ask again, or ask for something smaller."
CLOSED = "That question is no longer open. Mention me to start a new request."
SLOW_DOWN = "You're sending messages faster than I can handle. Please wait a minute and try again."

PAYLOAD = {
    "slack_channel": "C1", "thread_ts": "1.0", "ts": "1.5", "slack_user_id": "U9",
    "text": "yes", "is_dm": False,
}


# -- 1. restarts, timeouts, cancellation ----------------------------------------------------------

async def test_a_cancelled_run_is_reraised_and_its_retry_runs_nothing(
    slack, fake_redis, fake_db, slack_channel, routed, monkeypatch,
):
    fake_db.seed("pending_route_selections", pending_row(slack_channel["id"], "C1:1.0:U9"))

    async def cancelled(*a, **k):
        raise asyncio.CancelledError

    monkeypatch.setattr(channel_liaison_flow.workflow_executor, "execute_from_trigger", cancelled)
    await slack.event(type="message", channel="C1", ts="1.5", thread_ts="1.0", text="yes")
    job = fake_redis.jobs[0]
    with pytest.raises(asyncio.CancelledError):
        await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs)
    assert fake_db.tables["pending_route_selections"][0]["resolved"] is True

    posts_before = len(slack.sent)
    result = await worker.run_routed_trigger({"job_try": 2}, *job.args, **job.kwargs)
    assert result["status"] == "restarted"
    assert [p.text for p in slack.sent[posts_before:]] == [RESTARTED]
    assert slack.sent[-1].thread_ts == "1.0"
    assert routed == []
    # "yes" was not routed as a new request: no suggestion, no new pending row.
    assert len(fake_db.tables["pending_route_selections"]) == 1


async def test_a_retry_replies_once_and_touches_no_pending_row(slack, fake_redis, fake_db, slack_channel, pending_confirm):
    await slack.dm(ts="2.5", text="hello")
    job = fake_redis.jobs[0]
    await worker.run_routed_trigger({"job_try": 2}, *job.args, **job.kwargs)
    assert [p.text for p in slack.sent] == [RESTARTED]
    assert fake_db.tables["pending_route_selections"][0]["resolved"] is False


async def test_a_retry_of_a_telegram_job_replies_too(fake_db, telegram_channel, monkeypatch):
    sent = []

    async def record(channel, channel_type, text, payload=None):
        sent.append((channel_type, payload["chat_id"], text))
        return True

    monkeypatch.setattr(channel_replier, "send_channel_message", record)
    await worker.run_routed_trigger(
        {"job_try": 2}, telegram_channel["id"], "telegram", "hi", {}, {"chat_id": "1001", "chat_type": "private", "message_id": "7"},
    )
    assert sent == [("telegram", "1001", RESTARTED)]


async def test_the_time_limit_stops_the_run_and_says_so(slack, fake_redis, slack_channel, monkeypatch):
    async def slow(*a, **k):
        await asyncio.sleep(5)

    monkeypatch.setattr(routing_agent, "route_incoming_message", slow)
    monkeypatch.setattr(worker, "_RUN_LIMIT", 0.05)
    await slack.dm(ts="3.5", text="hello")
    job = fake_redis.jobs[0]
    result = await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs)
    assert result["status"] == "timeout"
    assert slack.sent[-1].text == TOO_LONG and slack.sent[-1].thread_ts == "3.5"


def test_the_limit_is_below_arqs_job_timeout():
    assert worker._RUN_LIMIT < worker._WORKFLOW_TIMEOUT


async def test_an_inner_timeout_error_is_not_the_time_limit(slack, fake_redis, slack_channel, monkeypatch):
    async def boom(*a, **k):
        raise TimeoutError("inner")

    monkeypatch.setattr(routing_agent, "route_incoming_message", boom)
    await slack.dm(ts="3.6", text="hello")
    job = fake_redis.jobs[0]
    result = await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs)
    assert result["status"] == "error"
    assert all(p.text != TOO_LONG for p in slack.sent)


# -- 2. no message text in logs ------------------------------------------------------------------------

async def test_a_failing_trigger_job_logs_the_exception_type_only(slack, fake_redis, slack_channel, monkeypatch, caplog):
    async def boom(*a, **k):
        raise ValueError("secret words")

    monkeypatch.setattr(routing_agent, "route_incoming_message", boom)
    await slack.dm(ts="4.5", text="secret words")
    job = fake_redis.jobs[0]
    caplog.set_level(logging.DEBUG)
    result = await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs)
    assert "secret words" not in caplog.text and "secret words" not in str(result)
    assert "ValueError" in caplog.text


async def test_the_result_of_a_trigger_job_holds_no_reply_text(slack, fake_redis, routed):
    await slack.dm(ts="4.6", text="write a memo")
    await work(fake_redis, 0)
    await slack.dm(ts="4.7", text="yes", thread_ts="4.6")
    result = await worker.run_routed_trigger({"job_try": 1}, *fake_redis.jobs[1].args, **fake_redis.jobs[1].kwargs)
    assert result["status"] == "routed"
    assert "Memo done" not in str(result)


def test_arqs_start_line_hides_trigger_arguments(caplog):
    worker.hide_trigger_arguments()
    worker.hide_trigger_arguments()  # idempotent
    arq_log = logging.getLogger("arq.worker")
    with caplog.at_level(logging.DEBUG, logger="arq.worker"):
        arq_log.info(
            "%6.2fs → %s(%s)", 0.0, "abc:run_routed_trigger", "('c1', 'slack', 'secret words', {})",
        )
        arq_log.info("%6.2fs → %s(%s)", 0.0, "abc:run_rag_extraction", "('visible',)")
    assert "secret words" not in caplog.text
    assert "abc:run_routed_trigger" in caplog.text
    assert "visible" in caplog.text


async def test_a_human_answer_is_not_logged(monkeypatch, caplog):
    async def no_log(*a, **k):
        return None

    monkeypatch.setattr("langgraph.types.interrupt", lambda data: "my secret answer")
    monkeypatch.setattr(human_node.activity_manager, "log_event", no_log)
    node = await human_node.create_human_node({"notification_channel": "trigger", "node_name": "human"})
    caplog.set_level(logging.DEBUG)
    await node({"messages": [], "actions": [], "trigger_context": {}})
    assert "my secret answer" not in caplog.text


# -- 3. a reply accepted only for a pending question must still be one -----------------------------------

async def test_the_job_is_told_it_expects_a_pending_question(slack, fake_redis, fake_db, slack_channel):
    fake_db.seed("pending_route_selections", pending_row(slack_channel["id"], "C1:1.0:U9"))
    await slack.event(type="message", channel="C1", ts="1.5", thread_ts="1.0", text="yes")
    await slack.event(type="app_mention", channel="C1", ts="2.5", text="<@UBOT> hi")
    first, second = fake_redis.jobs
    assert first.kwargs["expects_pending"] is True
    assert not second.kwargs.get("expects_pending")
    assert set(first.args[4]) == {"slack_channel", "thread_ts", "ts", "slack_user_id", "text", "is_dm"}


async def test_a_question_closed_before_the_job_runs_routes_nothing(slack, fake_redis, fake_db, slack_channel, routed):
    fake_db.seed("pending_route_selections", pending_row(slack_channel["id"], "C1:1.0:U9"))
    await slack.event(type="message", channel="C1", ts="1.5", thread_ts="1.0", text="yes")
    fake_db.tables["pending_route_selections"][0]["resolved"] = True
    job = fake_redis.jobs[0]
    result = await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs)
    assert result["status"] == "no_longer_open"
    assert [p.text for p in slack.sent] == [CLOSED]
    assert slack.sent[-1].thread_ts == "1.0"
    assert routed == []
    assert len(fake_db.tables["pending_route_selections"]) == 1


# -- 4. atomic claims -----------------------------------------------------------------------------------------

@pytest.fixture
def interrupt_row(sender_question, slack_channel) -> dict:
    return sender_question(sender_key="C1:1.0:U9")


async def test_a_second_reply_during_a_resume_does_not_resume_again(
    slack_channel, slack_api, interrupt_row, monkeypatch,
):
    resumed = []

    async def resume(workflow_id, thread_id, text, *a, **k):
        resumed.append(text)
        await asyncio.sleep(0)
        return {"response": "Done"}

    monkeypatch.setattr(routing_agent.workflow_executor, "resume_workflow", resume)
    stale = dict(interrupt_row)

    async def same_row(channel_id, sender_key):
        return [stale]

    monkeypatch.setattr(pending_interrupt_dal, "list_open_for_sender", same_row)
    results = await asyncio.gather(*[
        routing_agent._answer_what_waits(
            slack_channel, slack_channel["id"], "slack", "C1:1.0:U9", t, {}, PAYLOAD,
        )
        for t in ("first", "second")
    ])
    assert resumed == ["first"]
    assert [r["status"] for r in results].count("resumed") == 1
    assert [p["text"] for p in slack_api.posts] == ["Done"]


async def test_a_failed_resume_tells_the_sender_and_the_question_stays_closed(
    slack_channel, slack_api, interrupt_row, fake_db, monkeypatch,
):
    async def resume(*a, **k):
        raise RuntimeError("boom with secret words")

    monkeypatch.setattr(routing_agent.workflow_executor, "resume_workflow", resume)
    result = await routing_agent._answer_what_waits(
        slack_channel, slack_channel["id"], "slack", "C1:1.0:U9", "answer", {}, PAYLOAD,
    )
    assert result["status"] == "resume_error"
    assert "secret words" not in str(result)
    assert fake_db.tables["pending_interrupts"][0]["resolved"] is True
    assert [p["text"] for p in slack_api.posts] == [routing_agent.RESUME_FAILED_MESSAGE]


async def test_confirming_a_route_twice_runs_it_once(slack_channel, slack_api, fake_db, routed, monkeypatch):
    row = pending_row(slack_channel["id"], "C1:1.0:U9", event_payload=None)
    row["payload"]["event_payload"] = PAYLOAD
    fake_db.seed("pending_route_selections", row)
    stale = dict(row)
    results = await asyncio.gather(*[
        channel_liaison_flow.handle_pending_selection(
            slack_channel, slack_channel["id"], "slack", "C1:1.0:U9", stale, "yes", PAYLOAD,
        )
        for _ in range(2)
    ])
    assert len(routed) == 1
    assert sorted(r["status"] for r in results) == ["already_handled", "routed"]


# -- 5. limits ------------------------------------------------------------------------------------------------

async def test_one_sender_cannot_use_up_the_channel_limit(slack, fake_redis):
    for i in range(10):
        await slack.dm(ts=f"{20 + i}.1", user="U9", text=f"message {i}")
    assert len(fake_redis.jobs) == 8
    await slack.dm(ts="40.1", user="U8", text="from someone else")
    assert len(fake_redis.jobs) == 9
    notices = [p.text for p in slack.sent if p.text == SLOW_DOWN]
    assert notices == [SLOW_DOWN]  # once for U9, not for each dropped message
    assert slack.sent[-1].thread_ts == "28.1"


async def test_the_channel_limit_drops_with_one_notice_per_sender(slack, fake_redis, monkeypatch):
    monkeypatch.setattr(rate_limiter, "_RATE_LIMIT_PER_CHANNEL", 2)
    for i, user in enumerate(["U1", "U2", "U3", "U3", "U4"]):
        await slack.dm(ts=f"{50 + i}.1", user=user, text="hi")
    assert len(fake_redis.jobs) == 2
    assert [p.text for p in slack.sent] == [SLOW_DOWN, SLOW_DOWN]  # U3 and U4, once each


async def test_a_rate_limited_slack_event_keeps_its_key_and_is_acked(slack, fake_redis, monkeypatch):
    monkeypatch.setattr(rate_limiter, "_RATE_LIMIT_PER_SENDER", 0)
    r = await slack.dm(ts="60.1", text="hi")
    assert r.status_code == 200 and fake_redis.jobs == []


def test_the_sender_limit_defaults_to_8_per_window():
    assert rate_limiter._RATE_LIMIT_PER_SENDER == 8


async def test_telegram_has_the_sender_limit_and_the_notice_too(client, telegram_channel, fake_redis, monkeypatch):
    sent = []

    async def record(channel, channel_type, text, payload=None):
        sent.append((channel_type, payload["chat_id"], text))
        return True

    monkeypatch.setattr(channel_replier, "send_channel_message", record)
    monkeypatch.setattr(rate_limiter, "_RATE_LIMIT_PER_SENDER", 2)
    message = {"message_id": 7, "from": {"id": 42, "username": "a"}, "chat": {"id": 1001, "type": "private"}, "text": "hi"}
    for _ in range(4):
        update = {"update_id": next(telegram_update_ids), "message": message}
        await client.post(f"/webhooks/telegram/{telegram_channel['event_key']}", json=update, headers=telegram_headers("secret1"))
    assert len(fake_redis.jobs) == 2
    assert sent == [("telegram", "1001", SLOW_DOWN)]


# -- 6. escaping ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("<!channel> wake up", "&lt;!channel&gt; wake up"),
    ("<https://x.test|label>", "&lt;https://x.test|label&gt;"),
    ("a & b &amp; <c>", "a &amp; b &amp;amp; &lt;c&gt;"),
])
async def test_replies_are_escaped(slack_channel, slack_api, text, expected):
    assert await channel_replier.send_channel_message(slack_channel, "slack", text, PAYLOAD)
    assert slack_api.posts[0]["text"] == expected


async def test_a_long_text_of_ampersands_is_never_cut_inside_an_entity(slack_channel, slack_api):
    text = "&" * 9000
    assert await channel_replier.send_channel_message(slack_channel, "slack", text, PAYLOAD)
    parts = [p["text"] for p in slack_api.posts]
    assert len(parts) > 1
    assert all(len(p) <= slack_client.MAX_TEXT_LENGTH for p in parts)
    assert all(p == "&amp;" * (len(p) // 5) for p in parts)
    assert sum(len(p) // 5 for p in parts) == 9000


# -- 7. job id and dedup expiry -----------------------------------------------------------------------------------

async def test_the_duplicate_key_is_the_job_id_and_the_claim_is_extended_after_queueing(
    slack, fake_redis, slack_channel, monkeypatch,
):
    seen = {}
    real = fake_redis.arq_pool.enqueue_job

    async def watch(name, *args, **kwargs):
        key = next(k for k in fake_redis.redis.store if k.endswith(":D1:70.1"))
        seen["ttl_while_queueing"] = fake_redis.redis.expiry[key] - time.time()
        return await real(name, *args, **kwargs)

    monkeypatch.setattr(fake_redis.arq_pool, "enqueue_job", watch)
    await slack.dm(ts="70.1", text="hello")
    assert fake_redis.jobs[0].job_id == f"slack:{slack_channel['id']}:D1:70.1"
    assert seen["ttl_while_queueing"] <= 60
    key = next(k for k in fake_redis.redis.store if k.endswith(":D1:70.1"))
    assert fake_redis.redis.expiry[key] - time.time() > 3000


async def test_a_job_id_that_already_exists_counts_as_queued(slack, fake_redis, slack_channel):
    from types import SimpleNamespace as NS

    fake_redis.arq_pool.jobs.append(NS(name="x", args=(), kwargs={}, job_id=f"slack:{slack_channel['id']}:D1:71.1"))
    r = await slack.dm(ts="71.1", text="hello")
    assert r.status_code == 200
    assert len(fake_redis.jobs) == 1
    key = next(k for k in fake_redis.redis.store if k.endswith(":D1:71.1"))
    assert fake_redis.redis.expiry[key] - time.time() > 3000


async def test_extend_gives_the_key_a_new_expiry(fake_redis):
    await event_dedup.claim("k", 60)
    await event_dedup.extend("k", 3600)
    assert fake_redis.redis.expiry["event_dedup:k"] - time.time() > 3000


# -- 9, 12, 13. more filters -------------------------------------------------------------------------------------------

async def test_an_unmentioned_reply_that_starts_by_mentioning_someone_else_is_ignored(slack, fake_redis, fake_db, slack_channel):
    fake_db.seed("pending_route_selections", pending_row(slack_channel["id"], "C1:1.0:U9"))
    await slack.event(type="message", channel="C1", ts="1.2", thread_ts="1.0", text="<@U8> can you check?")
    await slack.event(type="message", channel="C1", ts="1.3", thread_ts="1.0", text="  <@U8|bob> hi")
    assert fake_redis.jobs == []
    await slack.event(type="message", channel="C1", ts="1.4", thread_ts="1.0", text="yes, thanks <@U8>")
    assert len(fake_redis.jobs) == 1


async def test_edited_events_are_ignored(slack, fake_redis):
    await slack.dm(ts="80.1", text="hello", edited={"user": "U9", "ts": "80.2"})
    assert fake_redis.jobs == []


async def test_group_dms_need_a_mention_like_channels(slack, fake_redis):
    await slack.event(type="message", channel="G1", ts="81.1", channel_type="mpim", text="talking")
    assert fake_redis.jobs == []
    await slack.event(type="message", channel="G1", ts="81.2", channel_type="mpim", text="<@UBOT> hello")
    (job,) = fake_redis.jobs
    assert job.args[4]["is_dm"] is False and job.args[4]["slack_channel"] == "G1"
    await slack.event(type="message", channel="G1", ts="81.3", channel_type="mpim", text="yes")
    assert len(fake_redis.jobs) == 1


async def test_a_thread_broadcast_in_a_channel_follows_the_thread_rules(slack, fake_redis, fake_db, slack_channel):
    await slack.event(type="message", channel="C1", ts="82.2", thread_ts="82.1", subtype="thread_broadcast", text="yes")
    assert fake_redis.jobs == []
    fake_db.seed("pending_route_selections", pending_row(slack_channel["id"], "C1:82.1:U9"))
    await slack.event(type="message", channel="C1", ts="82.3", thread_ts="82.1", subtype="thread_broadcast", text="yes")
    assert len(fake_redis.jobs) == 1 and fake_redis.jobs[0].kwargs["expects_pending"] is True


# -- 10, 13. a human node end to end through the pending interrupt -------------------------------------------------------

async def test_a_human_node_asks_with_its_content_and_the_answer_resumes_the_run(
    slack, slack_channel, fake_redis, fake_db, monkeypatch,
):
    async def no_log(*a, **k):
        return None

    asked = {}

    def capture(data):
        asked.update(data)
        return "approved"

    monkeypatch.setattr("langgraph.types.interrupt", capture)
    monkeypatch.setattr(human_node.activity_manager, "log_event", no_log)
    node = await human_node.create_human_node({"notification_channel": "trigger", "node_name": "human", "description": "Approve the memo?"})
    from langchain_core.messages import AIMessage

    state = {
        "messages": [AIMessage(content="Draft memo text", additional_kwargs={"agent": "writer"})],
        "actions": [], "trigger_context": {**PAYLOAD, "_channel_type": "slack"},
    }
    await node(state)
    assert asked["notification_channel"] == "chat"

    result = {
        "interrupted": True, "interrupt_prompt": asked["prompt"], "interrupt_content": asked["content"],
        "interrupt_node": asked["node"], "interrupt_id": "p-1", "thread_id": "t-9", "notification_channel": asked["notification_channel"],
    }
    payload = {**PAYLOAD, "thread_ts": "90.1", "ts": "90.1"}
    await interrupt_notify.store_and_notify_trigger_interrupt(
        slack_channel, slack_channel["id"], "slack", "C1:90.1:U9", "wf-1", result, payload,
    )
    question = slack.sent[-1]
    assert "Approve the memo?" in question.text and "Draft memo text" in question.text
    assert question.thread_ts == "90.1"
    (row,) = fake_db.tables["pending_interrupts"]
    row.setdefault("resolved", False)  # the column default in the real database

    resumed = []

    async def open_pauses(thread_id):
        return [pause_gate.WaitingPause("p-1", {"notification_channel": "chat"}, answered=False)]

    async def resume(workflow_id, thread_id, text, *a, **k):
        resumed.append((workflow_id, thread_id, text))
        return {"response": "Sent it"}

    monkeypatch.setattr(routing_agent.workflow_executor, "resume_workflow", resume)
    monkeypatch.setattr(pause_gate, "open_pauses", open_pauses)
    await slack.event(type="message", channel="C1", ts="90.2", thread_ts="90.1", text="looks good")
    job = fake_redis.jobs[0]
    assert job.kwargs["expects_pending"] is True
    await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs)
    assert resumed == [("wf-1", "t-9", "looks good")]
    assert slack.sent[-1].text == "Sent it" and slack.sent[-1].thread_ts == "90.1"
    assert fake_db.tables["pending_interrupts"][0]["resolved"] is True


async def test_a_telegram_trigger_prompt_includes_the_content_too(telegram_channel, fake_db, monkeypatch):
    sent = []

    async def record(channel, channel_type, text, payload=None):
        sent.append(text)
        return True

    monkeypatch.setattr(channel_replier, "send_channel_message", record)
    await interrupt_notify.store_and_notify_trigger_interrupt(
        telegram_channel, telegram_channel["id"], "telegram", "1001", "wf-1",
        {"interrupt_prompt": "Approve?", "interrupt_content": "The draft", "thread_id": "t", "notification_channel": "chat"},
        {"chat_id": "1001"},
    )
    assert "Approve?" in sent[0] and "The draft" in sent[0]


def test_sender_key_is_built_by_the_replier():
    from app.features.channels.slack_events import SlackMessage

    p = {"slack_channel": "C1", "thread_ts": "1.0", "slack_user_id": "U9"}
    assert SlackMessage("x", p).sender_key == channel_replier.extract_sender_key("slack", p)
