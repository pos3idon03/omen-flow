"""Failed runs are reported, long questions are split, and error text stays out of logs."""

import asyncio
import functools
import logging
from types import SimpleNamespace

import httpx
import pytest

from app.dal import pending_interrupt_dal, pending_route_selection_dal
from app.features.channels import channel_replier
from app.features.queue import worker
from app.features.workflow import (
    channel_liaison_flow,
    interrupt_notify,
    pause_gate,
    routing_agent,
    thread_lock,
    workflow_executor,
)
from tests.features.channels.test_slack_events import pending_row, routed  # noqa: F401

GENERIC = "Something went wrong while working on that request. Please ask again."
RESUME_FAILED = routing_agent.RESUME_FAILED_MESSAGE
CLOSED = "That question is no longer open. Mention me to start a new request."
PAYLOAD = {
    "slack_channel": "C1", "thread_ts": "1.0", "ts": "1.5", "slack_user_id": "U9",
    "text": "yes", "is_dm": False,
}


async def reply_job(slack, fake_redis, *, ts="1.5", thread="1.0", text="yes"):
    await slack.event(type="message", channel="C1", ts=ts, thread_ts=thread, text=text)
    job = fake_redis.jobs[-1]
    return await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs)


# -- 3. failed confirmed runs are reported ------------------------------------------------------------

async def test_a_confirmed_run_that_fails_tells_the_sender_once(slack, fake_redis, fake_db, slack_channel, routed, monkeypatch):
    row = pending_row(slack_channel["id"], "C1:1.0:U9")
    row["payload"]["event_payload"] = PAYLOAD
    fake_db.seed("pending_route_selections", row)

    async def boom(*a, **k):
        raise RuntimeError("secret words")

    monkeypatch.setattr(channel_liaison_flow.workflow_executor, "execute_from_trigger", boom)
    result = await reply_job(slack, fake_redis)
    assert result["status"] == "error"
    assert [p.text for p in slack.sent] == [GENERIC]
    assert slack.sent[-1].thread_ts == "1.0"
    assert fake_db.tables["pending_route_selections"][0]["resolved"] is True


async def test_a_confirmed_row_without_a_workflow_id_tells_the_sender(slack, fake_redis, fake_db, slack_channel):
    row = pending_row(slack_channel["id"], "C1:1.0:U9")
    row["payload"] = {"primary": {}, "alternatives": []}
    fake_db.seed("pending_route_selections", row)
    result = await reply_job(slack, fake_redis)
    assert result["status"] == "error"
    assert [p.text for p in slack.sent] == [GENERIC]


async def test_a_resume_that_works_but_cannot_store_the_next_question_tells_the_sender(
    slack, fake_redis, fake_db, slack_channel, monkeypatch,
):
    fake_db.seed("pending_interrupts", {
        "id": "pi-1", "channel_id": slack_channel["id"], "workflow_id": "wf-1", "thread_id": "t-1",
        "interrupt_prompt": "Which?", "sender_key": "C1:1.0:U9", "resolved": False,
    })

    async def resume(*a, **k):
        return {"interrupted": True, "interrupt_prompt": "Next?", "thread_id": "t-1"}

    async def cannot_store(*a, **k):
        raise RuntimeError("database down")

    monkeypatch.setattr(routing_agent.workflow_executor, "resume_workflow", resume)
    monkeypatch.setattr(routing_agent, "store_and_notify_trigger_interrupt", cannot_store)
    result = await reply_job(slack, fake_redis, text="the answer")
    assert result["status"] == "error"
    assert [p.text for p in slack.sent] == [GENERIC]


async def test_a_failed_resume_sends_only_the_specific_message(slack, fake_redis, fake_db, slack_channel, monkeypatch):
    fake_db.seed("pending_interrupts", {
        "id": "pi-1", "channel_id": slack_channel["id"], "workflow_id": "wf-1", "thread_id": "t-1",
        "interrupt_prompt": "Which?", "sender_key": "C1:1.0:U9", "resolved": False,
    })

    async def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(routing_agent.workflow_executor, "resume_workflow", boom)
    await reply_job(slack, fake_redis, text="the answer")
    assert [p.text for p in slack.sent] == [RESUME_FAILED]


async def test_an_inner_timeout_error_gets_the_generic_message(slack, fake_redis, slack_channel, monkeypatch):
    async def boom(*a, **k):
        raise TimeoutError("inner")

    monkeypatch.setattr(routing_agent, "route_incoming_message", boom)
    await slack.dm(ts="3.6", text="hello")
    job = fake_redis.jobs[0]
    await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs)
    assert [p.text for p in slack.sent] == [GENERIC]


# -- 2. long Telegram questions -------------------------------------------------------------------------

@pytest.fixture
def telegram_wire(monkeypatch):
    posts: list[dict] = []
    state = {"fail_on": None}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content)
        posts.append(body)
        ok = state["fail_on"] != len(posts)
        return httpx.Response(200, json={"ok": ok, "description": "nope"})

    stub = SimpleNamespace(
        AsyncClient=functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(handler)),
        Timeout=httpx.Timeout,
    )
    monkeypatch.setattr(channel_replier, "httpx", stub)
    return SimpleNamespace(posts=posts, state=state)


async def test_a_long_telegram_question_is_split_in_order(telegram_channel, telegram_wire, fake_db):
    content = "".join(f"line {i:05d}\n" for i in range(1000))  # about 11,000 characters
    assert len(content) > 4096
    await interrupt_notify.store_and_notify_trigger_interrupt(
        telegram_channel, telegram_channel["id"], "telegram", "1001", "wf-1",
        {"interrupt_prompt": "Approve?", "interrupt_content": content, "thread_id": "t", "notification_channel": "chat"},
        {"chat_id": "1001", "message_id": "7"},
    )
    texts = [p["text"] for p in telegram_wire.posts]
    assert len(texts) >= 3 and all(len(t) <= 4096 for t in texts)
    assert "".join(texts) == f"Approve?\n\n{content}"


async def test_a_question_that_cannot_be_delivered_is_logged(telegram_channel, telegram_wire, fake_db, caplog):
    telegram_wire.state["fail_on"] = 2
    caplog.set_level(logging.WARNING)
    await interrupt_notify.store_and_notify_trigger_interrupt(
        telegram_channel, telegram_channel["id"], "telegram", "1001", "wf-1",
        {"interrupt_prompt": "Approve?", "interrupt_content": "x" * 9000, "thread_id": "t", "notification_channel": "chat"},
        {"chat_id": "1001"},
    )
    assert any("not delivered" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    assert len(telegram_wire.posts) == 2  # stopped at the failed part


# -- 4. expects_pending after both checks ----------------------------------------------------------------

async def test_expecting_a_question_but_finding_none_replies_closed_instead_of_routing(
    slack_channel, slack_api, fake_db, routed,
):
    result = await routing_agent.route_incoming_message(
        slack_channel["id"], "slack", "yes", {}, PAYLOAD, expects_pending=True,
    )
    assert result["status"] == "no_longer_open"
    assert [p["text"] for p in slack_api.posts] == [CLOSED]
    assert routed == []


async def test_a_question_that_starts_like_an_approval_is_answered_too(slack, fake_redis, fake_db, slack_channel, monkeypatch):
    fake_db.seed("pending_interrupts", {
        "id": "pi-1", "channel_id": slack_channel["id"], "workflow_id": "wf-1", "thread_id": "t-1",
        "interrupt_prompt": "[Approval Required] ok?", "sender_key": "C1:1.0:U9", "resolved": False,
    })
    answers = []

    async def resume(workflow_id, thread_id, message, requester_user_id=None, from_channel=False):
        answers.append((workflow_id, thread_id, message))
        return {"response": "Done."}

    monkeypatch.setattr(routing_agent.workflow_executor, "resume_workflow", resume)
    await reply_job(slack, fake_redis, text="go ahead")
    assert answers == [("wf-1", "t-1", "go ahead")]
    assert [p.text for p in slack.sent] == ["Done."]


# -- 5. NO is conditional ----------------------------------------------------------------------------------

async def test_no_on_a_row_taken_meanwhile_changes_nothing(slack_channel, slack_api, fake_db, monkeypatch):
    row = pending_row(slack_channel["id"], "C1:1.0:U9")
    row["payload"] = {"primary": {"id": "wf-1", "name": "A"}, "alternatives": [{"id": "wf-2", "name": "B"}], "event_payload": PAYLOAD}
    fake_db.seed("pending_route_selections", row)
    stale = dict(row)
    fake_db.tables["pending_route_selections"][0]["resolved"] = True  # taken after the read

    async def same_row(channel_id, sender_key):
        return stale

    monkeypatch.setattr(pending_route_selection_dal, "get_active_for_sender", same_row)
    result = await channel_liaison_flow.try_handle_pending_selection(
        slack_channel, slack_channel["id"], "slack", "C1:1.0:U9", "no", {}, PAYLOAD,
    )
    assert result["status"] == "already_handled"
    assert fake_db.tables["pending_route_selections"][0]["state"] == "awaiting_confirm"
    assert slack_api.posts == []


async def test_no_moves_an_open_row_to_the_pick_state(slack_channel, slack_api, fake_db):
    row = pending_row(slack_channel["id"], "C1:1.0:U9")
    row["payload"] = {"primary": {"id": "wf-1", "name": "A"}, "alternatives": [{"id": "wf-2", "name": "B"}], "event_payload": PAYLOAD}
    fake_db.seed("pending_route_selections", row)
    result = await channel_liaison_flow.try_handle_pending_selection(
        slack_channel, slack_channel["id"], "slack", "C1:1.0:U9", "no", {}, PAYLOAD,
    )
    assert result["status"] == "awaiting_pick"
    assert fake_db.tables["pending_route_selections"][0]["state"] == "awaiting_pick"


# -- 6. the limit stays positive ------------------------------------------------------------------------------

@pytest.mark.parametrize("timeout", [1, 10, 30, 31, 600, 14400])
def test_the_trigger_limit_is_positive_and_below_the_job_timeout(timeout):
    limit = worker.trigger_run_limit(timeout)
    assert 0 < limit <= timeout
    assert limit < timeout or timeout == 1


# -- 7. a resume stopped by the limit is closed in Live Runs ---------------------------------------------------

@pytest.mark.parametrize("name", ["resume_workflow", "execute_from_trigger"])
async def test_a_cancelled_run_writes_the_terminal_event(monkeypatch, fake_redis, name):
    events = []

    async def log_event(**kwargs):
        events.append(kwargs["event_type"])

    async def compiled(workflow_id):
        return object(), {"name": "wf"}

    async def cancelled(*a, **k):
        raise asyncio.CancelledError

    async def nothing(*a, **k):
        return None

    async def soul(*a, **k):
        return {}

    async def asked(*a, **k):
        return pause_gate.Continuation(None)

    monkeypatch.setattr(pause_gate, "typed_resume", asked)
    monkeypatch.setattr(workflow_executor.activity_manager, "log_event", log_event)
    monkeypatch.setattr(workflow_executor, "_get_or_compile", compiled)
    monkeypatch.setattr(workflow_executor, "_build_run_config", lambda *a, **k: {})
    monkeypatch.setattr(workflow_executor, "_run_graph", cancelled)
    monkeypatch.setattr(workflow_executor, "_cleanup_workflow_documents", nothing)
    monkeypatch.setattr(workflow_executor, "_cleanup_ephemeral_stores", nothing)
    monkeypatch.setattr(workflow_executor, "retrieve_soul_context", soul)
    monkeypatch.setattr(workflow_executor, "_retrieve_memories_safe", nothing)
    monkeypatch.setattr(workflow_executor, "_extract_tool_map_from_manifest", lambda m: {})
    run = getattr(workflow_executor, name)
    args = ("wf-1", "t-1", "answer") if name == "resume_workflow" else ("wf-1", "slack", PAYLOAD)
    with pytest.raises(asyncio.CancelledError):
        await run(*args)
    assert events[-1] == "workflow_error"


# -- 8. broadcasts and groups are not answers ---------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "<!subteam^S123|@team> look", "<!here> look", "<!channel> look", " <!everyone> look", "<!subteam^S123> look",
])
async def test_an_unmentioned_reply_that_opens_with_a_broadcast_is_ignored(slack, fake_redis, fake_db, slack_channel, text):
    fake_db.seed("pending_route_selections", pending_row(slack_channel["id"], "C1:1.0:U9"))
    await slack.event(type="message", channel="C1", ts="1.2", thread_ts="1.0", text=text)
    assert fake_redis.jobs == []


# -- 9. error text stays out of logs --------------------------------------------------------------------------------

async def test_graph_errors_are_logged_by_type(caplog, fake_redis):
    class Compiled:
        checkpointer = object()

        def astream(self, *a, **k):
            raise RuntimeError("purple elephant")

    async def resume(*a, **k):
        raise KeyError("purple elephant")

    caplog.set_level(logging.DEBUG)
    original = workflow_executor._auto_resume_from_checkpoint
    workflow_executor._auto_resume_from_checkpoint = resume
    try:
        with pytest.raises(Exception):
            async with thread_lock.hold("t-1"):
                await workflow_executor._run_graph(Compiled(), {}, {"configurable": {"thread_id": "t-1"}})
        Compiled.checkpointer = None
        with pytest.raises(Exception):
            async with thread_lock.hold("t-1"):
                await workflow_executor._run_graph(Compiled(), {}, {"configurable": {"thread_id": "t-1"}})
    finally:
        workflow_executor._auto_resume_from_checkpoint = original
    assert "purple elephant" not in caplog.text
    assert "RuntimeError" in caplog.text


async def test_a_failing_liaison_call_is_logged_by_type(monkeypatch, caplog):
    from app.features.workflow.workflows_liaison_internal import liaison_llm

    def boom(*a, **k):
        raise RuntimeError("purple elephant")

    monkeypatch.setattr(liaison_llm, "init_chat_llm_from_db", boom)
    caplog.set_level(logging.DEBUG)
    out = await liaison_llm._try_liaison_call(
        {}, [], set(), thread_id="t", activity_source="routing", activity_actor="a",
    )
    assert out is None
    assert "purple elephant" not in caplog.text and "RuntimeError" in caplog.text


async def test_a_failing_routing_log_is_logged_by_type(monkeypatch, caplog):
    async def boom(data):
        raise RuntimeError("purple elephant")

    monkeypatch.setattr(routing_agent.routing_log_dal, "create_log", boom)
    caplog.set_level(logging.DEBUG)
    await routing_agent._create_log("c", "slack", "m", {}, [], [])
    assert "purple elephant" not in caplog.text and "RuntimeError" in caplog.text
