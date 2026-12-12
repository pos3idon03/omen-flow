"""Approvals answered in Slack or in the app: shared bots only, first answer wins."""

import asyncio
import dataclasses
import json
import logging
import uuid
from urllib.parse import urlencode

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from postgrest.exceptions import APIError

from app.dal import approval_dal, trigger_channel_dal
from app.features.approvals import approval_manager, approval_settings
from app.features.auth.context import AuthContext
from app.features.channels import channel_manager, slack_approval
from app.features.exchange import sanitizer
from app.features.queue import queue_manager, worker
from app.features.workflow import channel_liaison_flow, workflow_executor
from app.graph.nodes import human_node
from app.graph.nodes.agent_node import tool_execution
from app.graph.state import WorkflowState
from app.utils.encryption import encrypt_value
from app.utils.errors import BackpressureError, WorkflowBuilderError
from tests.conftest import SLACK_SIGNING_SECRET, sign_slack

FAILED = "Your answer could not be saved. Please click again in a moment."


def bot_row(**fields) -> dict:
    return {
        "channel_type": "slack", "name": "Bot", "is_active": True, "user_id": None,
        "config": {
            "bot_token": encrypt_value("xoxb-other"), "signing_secret": encrypt_value(SLACK_SIGNING_SECRET),
            "bot_user_id": "UOTHER", "team_id": "T1",
        },
        **fields,
    }


@pytest.fixture
def shared_bot(slack_channel):
    return slack_channel


@pytest.fixture
def personal_bot(fake_db):
    row = bot_row(id="chan-personal", event_key="personalkey", user_id="user-7")
    fake_db.seed("trigger_channels", row)
    return row


@pytest.fixture
def other_bot(fake_db):
    row = bot_row(id="chan-other", event_key="otherkey")
    fake_db.seed("trigger_channels", row)
    return row


def slack_interrupt(**fields) -> dict:
    """What ``_check_interrupt`` returns for a human node that asks in Slack."""
    return {
        "interrupted": True, "interrupt_prompt": "Send the invoice?", "interrupt_node": "approver",
        "interrupt_type": "input", "interrupt_content": "Invoice 42", "notification_channel": "slack",
        "slack_bot_id": "chan-sl-1", "slack_channel_id": "C1",
        "approval_metadata": {"agent_name": "approver", "action_type": "input"}, **fields,
    }


def approval_row(**fields) -> dict:
    return {
        "id": str(uuid.uuid4()), "workflow_id": "wf-1", "workflow_name": "Invoices", "thread_id": "t-1",
        "node_name": "approver", "title": "Invoices requires approval", "description": "Invoice 42",
        "status": "pending", "requested_by": None, "interrupt_data": slack_interrupt(),
        "metadata": {"agent_name": "approver"}, **fields,
    }


@pytest.fixture
def pending_slack_approval(fake_db, shared_bot):
    row = approval_row()
    fake_db.seed("approvals", row)
    return row


@pytest.fixture
def app_user(monkeypatch):
    """Signed-in user ids are UUIDs, as the approvals table needs."""
    user = AuthContext.dev_unrestricted()
    user = dataclasses.replace(user, user_id=str(uuid.uuid4()))
    monkeypatch.setattr(AuthContext, "dev_unrestricted", classmethod(lambda cls: user))
    return user


@pytest.fixture
def dispatch(fake_db, shared_bot, slack):
    async def run(**fields):
        await workflow_executor._dispatch_approval(
            slack_interrupt(**fields), "t-1", "wf-1",
            requested_by=None, workflow_name="Invoices", user_message="please bill them",
        )

    return run


def stored(fake_db) -> dict:
    return fake_db.rows("approvals")[0]


# -- who may click ------------------------------------------------------------------------------------

async def test_personal_bot_cannot_approve(slack, personal_bot, pending_slack_approval, fake_redis):
    r = await slack.click(personal_bot, f"{pending_slack_approval['id']}|approved")
    assert r.status_code == 403
    assert (await approval_dal.get_approval(pending_slack_approval["id"]))["status"] == "pending"
    assert fake_redis.jobs == []


async def test_a_personal_bot_cannot_approve_even_when_the_approval_names_it(slack, personal_bot, fake_db, fake_redis):
    row = approval_row(interrupt_data=slack_interrupt(slack_bot_id=personal_bot["id"]))
    fake_db.seed("approvals", row)
    assert (await slack.click(personal_bot, f"{row['id']}|approved")).status_code == 403
    assert stored(fake_db)["status"] == "pending" and fake_redis.jobs == []


async def test_another_shared_bot_cannot_approve(slack, other_bot, pending_slack_approval, fake_db, fake_redis):
    assert (await slack.click(other_bot, f"{pending_slack_approval['id']}|approved")).status_code == 403
    assert stored(fake_db)["status"] == "pending" and fake_redis.jobs == []


async def test_a_click_from_another_slack_channel_is_refused(slack, shared_bot, pending_slack_approval, fake_db, fake_redis):
    r = await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved", channel="C2")
    assert r.status_code == 403
    assert stored(fake_db)["status"] == "pending" and fake_redis.jobs == []


@pytest.mark.parametrize("data", [
    {}, {"notification_channel": "approvals_page"},
    slack_interrupt(notification_channel="approvals_page"), slack_interrupt(slack_bot_id=""),
    slack_interrupt(slack_channel_id=""), None,
])
async def test_an_approval_never_sent_to_slack_cannot_be_clicked(slack, shared_bot, fake_db, fake_redis, data):
    row = approval_row(interrupt_data=data)
    fake_db.seed("approvals", row)
    assert (await slack.click(shared_bot, f"{row['id']}|approved")).status_code == 403
    assert stored(fake_db)["status"] == "pending" and fake_redis.jobs == []


async def test_an_unknown_approval_is_refused(slack, shared_bot, fake_redis):
    assert (await slack.click(shared_bot, f"{uuid.uuid4()}|approved")).status_code == 403
    assert fake_redis.jobs == []


async def test_an_unsigned_click_is_refused(slack, shared_bot, pending_slack_approval, fake_db, fake_redis):
    body = urlencode({"payload": "{}"}).encode()
    assert (await slack.interact(shared_bot, body, headers={})).status_code == 401
    stale = sign_slack(body, timestamp=1)
    assert (await slack.interact(shared_bot, body, headers=stale)).status_code == 401
    assert stored(fake_db)["status"] == "pending" and fake_redis.jobs == []


# -- malformed clicks -----------------------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    b"", b"payload=", b"payload=%7B", b"other=1", b"payload=[]", b"payload=1", b"\xff\xfe", b"payload=%FF",
    b"payload=%7B%7D&payload=%7B%7D", b"payload=" + b"[" * 100_000,
])
async def test_a_malformed_payload_is_a_400(slack, shared_bot, body):
    assert (await slack.interact(shared_bot, body)).status_code == 400


@pytest.mark.parametrize("payload", [
    {}, {"type": "view_submission"}, {"type": "block_actions"}, {"type": "block_actions", "actions": "x"},
    {"type": "block_actions", "actions": [1, None]},
    {"type": "block_actions", "actions": [{"action_id": ["workflow_approve"]}]},
    {"type": "block_actions", "actions": [{"action_id": "something_else", "value": "x"}]},
])
async def test_other_interactions_are_ignored(slack, shared_bot, payload, fake_redis):
    r = await slack.interact(shared_bot, urlencode({"payload": json.dumps(payload)}).encode())
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert fake_redis.jobs == []


@pytest.mark.parametrize("value", [
    "", "|", "approved", "not-a-uuid|approved", "{id}", "{id}|", "{id}|maybe", "{id}|approved|x", "{id}|APPROVED",
])
async def test_a_malformed_button_value_is_a_400(slack, shared_bot, pending_slack_approval, fake_db, fake_redis, value):
    r = await slack.click(shared_bot, value.format(id=pending_slack_approval["id"]), action_id="workflow_approve")
    assert r.status_code == 400
    assert stored(fake_db)["status"] == "pending" and fake_redis.jobs == []


async def test_an_action_that_disagrees_with_its_value_is_a_400(slack, shared_bot, pending_slack_approval, fake_db):
    r = await slack.click(shared_bot, f"{pending_slack_approval['id']}|rejected", action_id="workflow_approve")
    assert r.status_code == 400 and stored(fake_db)["status"] == "pending"


@pytest.mark.parametrize("missing", ["user", "channel"])
async def test_a_click_without_a_user_or_channel_changes_nothing(slack, shared_bot, pending_slack_approval, fake_db, missing):
    payload = {
        "type": "block_actions", "user": {"id": "U9"}, "channel": {"id": "C1"},
        "actions": [{"action_id": "workflow_approve", "value": f"{pending_slack_approval['id']}|approved"}],
    }
    payload[missing] = "x"
    r = await slack.interact(shared_bot, urlencode({"payload": json.dumps(payload)}).encode())
    assert r.status_code == 400 and stored(fake_db)["status"] == "pending"


# -- one answer wins --------------------------------------------------------------------------------------

async def test_a_click_resolves_records_who_and_resumes(slack, shared_bot, pending_slack_approval, fake_db, fake_redis, slack_api):
    r = await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved", user="U42")
    assert r.status_code == 200
    row = stored(fake_db)
    assert row["status"] == "approved" and row["resolved_at"]
    assert row["metadata"] == {"agent_name": "approver", "resolved_via": "slack", "slack_user_id": "U42"}
    assert row.get("resolved_by") is None  # a UUID column: a Slack id does not fit there
    [job] = fake_redis.jobs
    assert job.name == "run_user_resume"
    assert job.args[1:] == ("wf-1", "t-1", "approved", None, None)
    assert slack_api.responses == [
        {"text": "Approved by <@U42>: Invoices requires approval", "replace_original": "true"},
    ]


async def test_second_click_changes_nothing(slack, shared_bot, pending_slack_approval, fake_redis, slack_api):
    await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved")
    await slack.click(shared_bot, f"{pending_slack_approval['id']}|rejected")
    assert [j.name for j in fake_redis.jobs] == ["run_user_resume"]
    assert (await approval_dal.get_approval(pending_slack_approval["id"]))["status"] == "approved"
    # Only the person who clicked late is told; the first answer stays in the channel.
    assert slack_api.responses[1:] == [{"text": "This request was already approved."}]


async def test_an_answer_in_the_app_wins_over_a_later_click(client, app_user, slack, shared_bot, pending_slack_approval, fake_db, fake_redis, slack_api):
    r = await client.post(f"/approvals/{pending_slack_approval['id']}/resolve", json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["run_id"] == fake_redis.jobs[0].args[0]
    assert stored(fake_db)["metadata"]["resolved_via"] == "app"
    assert stored(fake_db)["resolved_by"] == app_user.user_id
    assert (await slack.click(shared_bot, f"{pending_slack_approval['id']}|rejected")).status_code == 200
    assert slack_api.responses == [{"text": "This request was already approved.", "replace_original": "true"}]
    assert len(fake_redis.jobs) == 1 and stored(fake_db)["status"] == "approved"


async def test_a_click_wins_over_a_later_answer_in_the_app(client, slack, shared_bot, pending_slack_approval, fake_db, fake_redis):
    await slack.click(shared_bot, f"{pending_slack_approval['id']}|rejected")
    r = await client.post(f"/approvals/{pending_slack_approval['id']}/resolve", json={"decision": "approved"})
    assert r.status_code == 409
    assert stored(fake_db)["status"] == "rejected" and stored(fake_db)["metadata"]["resolved_via"] == "slack"
    assert [j.args[3] for j in fake_redis.jobs] == ["rejected"]


async def test_answers_that_both_saw_it_pending_queue_one_resume(pending_slack_approval, fake_db, fake_redis, monkeypatch):
    read = approval_dal.get_approval
    waiting = asyncio.Barrier(2)

    async def read_together(approval_id):
        row = await read(approval_id)
        if row["status"] == "pending" and not waiting.broken and waiting.n_waiting < 2:
            await waiting.wait()
        return row

    monkeypatch.setattr(approval_dal, "get_approval", read_together)
    results = await asyncio.gather(
        approval_manager.resolve_approval(pending_slack_approval["id"], "approved", None, resolved_via="app"),
        approval_manager.resolve_approval(pending_slack_approval["id"], "rejected", None, resolved_via="slack", slack_user_id="U9"),
        return_exceptions=True,
    )
    losers = [r for r in results if isinstance(r, Exception)]
    assert len(losers) == 1 and losers[0].status_code == 409
    [job] = fake_redis.jobs
    assert job.args[3] == stored(fake_db)["status"]


async def test_resolve_if_pending_is_conditional(pending_slack_approval, fake_db):
    key = pending_slack_approval["id"]
    assert (await approval_dal.resolve_if_pending(key, {"status": "approved"}))["status"] == "approved"
    assert await approval_dal.resolve_if_pending(key, {"status": "rejected"}) is None
    assert stored(fake_db)["status"] == "approved"


# -- the resume cannot be queued -----------------------------------------------------------------------------

async def test_a_resume_that_cannot_be_queued_reopens_the_approval(client, slack, shared_bot, pending_slack_approval, fake_db, fake_redis, slack_api, monkeypatch, caplog):
    async def overloaded():
        return True

    with monkeypatch.context() as m:
        m.setattr(queue_manager.backpressure, "is_overloaded", overloaded)
        assert (await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved")).status_code == 200
        assert slack_api.responses == [{"text": FAILED}]  # the buttons stay
        r = await client.post(
            f"/approvals/{pending_slack_approval['id']}/resolve", json={"decision": "rejected", "feedback": "no"},
        )
        assert r.status_code == 503
    row = stored(fake_db)
    assert row["status"] == "pending" and row["metadata"] == {"agent_name": "approver"}
    assert not row["resolved_at"] and not row["feedback"]
    assert fake_redis.jobs == []
    assert pending_slack_approval["id"] in caplog.text and "BackpressureError" in caplog.text
    # Now it works, from either place.
    await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved")
    assert stored(fake_db)["status"] == "approved" and len(fake_redis.jobs) == 1


async def test_a_lost_queue_reply_cannot_resume_twice(slack, shared_bot, pending_slack_approval, fake_db, fake_redis, monkeypatch):
    """The job was stored but the reply got lost: the retry finds the same job."""
    real = fake_redis.arq_pool.enqueue_job

    async def stored_then_lost(*a, **k):
        await real(*a, **k)
        raise ConnectionError("connection lost")

    with monkeypatch.context() as m:
        m.setattr(fake_redis.arq_pool, "enqueue_job", stored_then_lost)
        await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved")
    assert stored(fake_db)["status"] == "pending"
    await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved")
    assert stored(fake_db)["status"] == "approved" and len(fake_redis.jobs) == 1


async def test_an_approval_that_cannot_be_reopened_is_reported(pending_slack_approval, fake_db, fake_redis, monkeypatch, caplog):
    async def fails(*a, **k):
        raise BackpressureError()

    async def db_down(*a, **k):
        raise RuntimeError("secret words")

    monkeypatch.setattr(queue_manager, "enqueue_user_resume", fails)
    monkeypatch.setattr(approval_dal, "reopen", db_down)
    with pytest.raises(WorkflowBuilderError) as err:
        await approval_manager.resolve_approval(pending_slack_approval["id"], "approved", None)
    assert err.value.status_code == 503
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert any(pending_slack_approval["id"] in m and "not reopened" in m for m in errors)
    assert "secret words" not in caplog.text


# -- the reply to the click ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://evil.example/x", "https://hooks.slack.com.evil.example/x", "http://hooks.slack.com/x", "", None, 5,
])
async def test_a_response_url_outside_slack_is_never_called(slack, shared_bot, pending_slack_approval, fake_db, fake_redis, slack_api, url):
    r = await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved", response_url=url)
    assert r.status_code == 200 and slack_api.requests == []
    assert stored(fake_db)["status"] == "approved" and len(fake_redis.jobs) == 1


async def test_nothing_secret_is_logged(slack, shared_bot, pending_slack_approval, caplog):
    caplog.set_level(logging.DEBUG)
    await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved")
    await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved", response_url="https://evil.example/responsekey9")
    assert "/webhooks/slack/***/interactivity" in caplog.text
    for secret in (shared_bot["event_key"], "responsekey9", "xoxb", SLACK_SIGNING_SECRET, "Invoice 42", "legacy-token"):
        assert secret not in "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))


# -- sending ---------------------------------------------------------------------------------------------------------

async def test_the_row_exists_before_the_message_and_its_id_is_on_the_buttons(dispatch, fake_db, slack):
    await dispatch()
    row = stored(fake_db)
    assert row["status"] == "pending" and row["interrupt_data"]["slack_bot_id"] == "chan-sl-1"
    [message] = slack.sent
    assert message.channel == "C1" and message.text == "Send the invoice?"
    buttons = next(b for b in message.blocks if b["type"] == "actions")["elements"]
    assert [(b["action_id"], b["value"]) for b in buttons] == [
        ("workflow_approve", f"{row['id']}|approved"), ("workflow_reject", f"{row['id']}|rejected"),
    ]


async def test_dispatching_the_same_pause_again_sends_no_second_message(dispatch, fake_db, slack):
    await dispatch()
    await dispatch()
    assert len(fake_db.rows("approvals")) == 1 and len(slack.sent) == 1


async def test_missing_bot_still_waits_in_the_app(dispatch, fake_db, slack, caplog):
    await dispatch(slack_bot_id="deleted", slack_channel_id="C1")
    assert fake_db.rows("approvals")[0]["status"] == "pending"
    assert slack.sent == [] and "deleted" in caplog.text


@pytest.mark.parametrize("change", [{"is_active": False}, {"user_id": "user-7"}, {"channel_type": "telegram"}])
async def test_a_bot_changed_after_saving_is_treated_as_missing(dispatch, fake_db, slack, caplog, change):
    fake_db.rows("trigger_channels")[0].update(change)
    await dispatch()
    assert stored(fake_db)["status"] == "pending"
    assert slack.sent == [] and "chan-sl-1" in caplog.text


async def test_settings_with_only_the_old_key_wait_in_the_app(fake_db, slack, dispatch):
    old = {"notification_channel": "slack", "slack_tool_id": "chan-sl-1", "slack_channel_id": "C1"}
    guard = tool_execution.build_guard_data("send_mail", {"to": "a"}, "agent", {"enabled": True, **old})
    _, fields = human_node._resolve_static_channel("slack", old)
    for data in (guard, fields):
        assert data["slack_channel_id"] == "C1"
        assert "slack_bot_id" not in data and "slack_tool_id" not in data
    await dispatch(slack_bot_id=None)
    assert stored(fake_db)["status"] == "pending" and slack.sent == []


async def test_a_slack_outage_leaves_the_approval_in_the_app(dispatch, fake_db, slack_api, monkeypatch, caplog):
    import httpx

    monkeypatch.setattr(slack_api, "handle", lambda request: httpx.Response(200, json={"ok": False, "error": "not_in_channel"}))
    transport = httpx.MockTransport(slack_api.handle)
    monkeypatch.setattr("app.features.channels.slack_client._client", lambda: httpx.AsyncClient(transport=transport))
    await dispatch()
    assert stored(fake_db)["status"] == "pending"
    assert "not_in_channel" in caplog.text and "Invoice 42" not in caplog.text


async def test_the_question_to_the_sender_creates_no_approval(dispatch, fake_db, slack):
    await dispatch(notification_channel="chat")
    assert fake_db.rows("approvals") == [] and slack.sent == []


async def test_a_guard_shows_what_the_tool_would_do(dispatch, slack):
    await dispatch(
        interrupt_type="guard", interrupt_content=None, tool_name="send_mail",
        tool_args={"to": "ceo@example.com", "body": "Hello"},
    )
    text = json.dumps(slack.sent[0].blocks)
    assert "to: ceo@example.com" in text and "body: Hello" in text


def sections(blocks: list[dict]) -> list[str]:
    return [b["text"]["text"] for b in blocks if b["type"] == "section"]


async def test_outside_text_is_escaped_and_not_parsed(dispatch, slack):
    await dispatch(interrupt_prompt="<!channel> & <@U1>", interrupt_content="<https://evil|ok>\n``` *Approved* @here")
    [message] = slack.sent
    assert message.text == "&lt;!channel&gt; &amp; &lt;@U1&gt;"
    prompt, content = sections(message.blocks)
    assert "<" not in prompt + content
    assert content.count("```") == 2  # the text cannot close the code block early
    assert all(b["text"]["verbatim"] is True for b in message.blocks if b["type"] == "section")


@pytest.mark.parametrize("char", ["x", "&", "<"])
async def test_long_text_is_shortened_and_says_so(dispatch, slack, char):
    await dispatch(interrupt_prompt=char * 9000, interrupt_content=char * 9000)
    [message] = slack.sent  # one message, not one per part
    for text in sections(message.blocks):
        assert 2500 < len(text) <= 3000
        assert text.endswith("(shortened; the full text is in the app)")
        assert "&am…" not in text and "&l…" not in text
    assert len(message.text) <= 3000


async def test_text_that_fits_is_not_marked(dispatch, slack):
    await dispatch(interrupt_content="x" * 2000)
    assert "shortened" not in json.dumps(slack.sent[0].blocks)


async def test_a_blank_prompt_still_gives_a_valid_message(dispatch, slack):
    await dispatch(interrupt_prompt=" \n", interrupt_content="  ")
    [message] = slack.sent
    assert message.text.strip() and all(t.strip() for t in sections(message.blocks))


def test_arguments_cut_before_the_message_say_so():
    data = tool_execution.build_guard_data("send_mail", {"body": "x" * 5000, "to": "a"}, "agent", {})
    assert data["tool_args"]["body"].endswith("(shortened)") and data["tool_args"]["to"] == "a"


# -- one pause, one message, through a real graph ---------------------------------------------------------------------

@pytest.fixture
async def paused_run(monkeypatch, fake_db, shared_bot):
    """A real graph with one human node that asks in Slack."""
    node = await human_node.create_human_node({
        "node_name": "approver", "description": "Send the invoice?", "notification_channel": "slack",
        "slack_bot_id": shared_bot["id"], "slack_channel_id": "C1",
    })
    builder = StateGraph(WorkflowState)
    builder.add_node("approver", node)
    builder.add_edge(START, "approver")
    builder.add_edge("approver", END)
    compiled = builder.compile(checkpointer=MemorySaver())

    async def get_compiled(workflow_id):
        return compiled, {"id": workflow_id, "name": "Invoices", "nodes": []}

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(workflow_executor, "_get_or_compile", get_compiled)
    monkeypatch.setattr(workflow_executor, "retrieve_soul_context", nothing)
    monkeypatch.setattr(workflow_executor, "_retrieve_memories_safe", nothing)
    monkeypatch.setattr(workflow_executor, "_dispatch_evaluation", nothing)
    monkeypatch.setattr(workflow_executor, "_dispatch_memory_extraction", nothing)
    return compiled


PAYLOAD = {"slack_channel": "C7", "thread_ts": "1.0", "ts": "1.0", "slack_user_id": "U9", "text": "bill", "is_dm": False}


async def test_one_pause_sends_one_message_and_a_click_finishes_the_run(paused_run, slack, shared_bot, fake_db, fake_redis):
    out = await channel_liaison_flow._execute_selected(
        shared_bot, shared_bot["id"], "slack", "C7:1.0:U9", "wf-1", PAYLOAD, None,
    )
    assert out["interrupted"] is True
    assert [m.channel for m in slack.sent] == ["C1"]
    assert fake_db.rows("pending_interrupts") == []
    [row] = fake_db.rows("approvals")

    assert (await slack.click(shared_bot, f"{row['id']}|approved")).status_code == 200
    [job] = fake_redis.jobs
    result = await worker.run_user_resume({"job_try": 1}, *job.args, **job.kwargs)
    assert result["status"] == "completed"
    state = await paused_run.aget_state({"configurable": {"thread_id": row["thread_id"]}})
    assert state.next == () and state.values["messages"][-1].content == "approved"
    assert len(slack.sent) == 1 and len(fake_db.rows("approvals")) == 1


async def test_a_run_from_a_personal_bot_is_visible_to_its_owner(paused_run, slack, personal_bot, fake_db):
    owner = str(uuid.uuid4())
    await channel_liaison_flow._execute_selected(
        {**personal_bot, "user_id": owner}, personal_bot["id"], "slack", "C7:1.0:U9", "wf-1", PAYLOAD, None,
    )
    assert stored(fake_db)["requested_by"] == owner


# -- saving -------------------------------------------------------------------------------------------------------------

def settings_in(place: str, bot_id) -> dict:
    block = {"enabled": True, "notification_channel": "slack", "slack_bot_id": bot_id, "slack_channel_id": "C1"}
    return {
        "top": block, "skill": {"skill_approval_configs": {"s0": {"enabled": False}, "s1": block}},
        "gate": {"gate_config": block},
    }[place]


PLACES = ["top", "skill", "gate"]


WF, NODE, AGENT = (str(uuid.uuid4()) for _ in range(3))


@pytest.fixture
def saved(fake_db):
    fake_db.seed("workflows", {"id": WF, "name": "W"})
    fake_db.seed("nodes", {"id": NODE, "workflow_id": WF, "node_type": "human", "name": "N", "config": {}})
    fake_db.seed("standalone_agents", {"id": AGENT, "name": "A", "config": {}})
    return fake_db


async def save_everywhere(client, config) -> list[int]:
    node = {"node_type": "human", "name": "X", "config": config}
    bundle = {
        "schema_version": "1.0",
        "workflows": [{"id": "w", "name": "I", "nodes": [{"id": "n", "node_type": "human", "name": "X", "config": config}], "edges": []}],
        "agents": [],
    }
    agents = {"schema_version": "1.0", "workflows": [], "agents": [{"id": "a", "name": "I", "config": config}]}
    responses = [
        await client.post(f"/workflows/{WF}/nodes", json=node),
        await client.put(f"/workflows/{WF}/nodes/{NODE}", json={"config": config}),
        await client.post("/agents", json={"name": "B", "config": config}),
        await client.put(f"/agents/{AGENT}", json={"config": config}),
        *[
            await client.post("/exchange/import", files={"file": ("b.json", json.dumps(b), "application/json")})
            for b in (bundle, agents)
        ],
    ]
    return [r.status_code for r in responses]


@pytest.fixture(autouse=True)
def importable(monkeypatch):
    from app.features.exchange import import_service

    async def names():
        return set()  # the fake database has no embedded counts

    monkeypatch.setattr(import_service, "_fetch_existing_workflow_names", names)


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("bad", ["chan-personal", "chan-tg-1", "deleted", 7, ["chan-sl-1"]])
async def test_saving_a_bot_that_is_not_a_shared_slack_bot_is_refused(client, saved, shared_bot, personal_bot, telegram_channel, place, bad):
    before = json.dumps(saved.tables, default=str)
    assert await save_everywhere(client, settings_in(place, bad)) == [400] * 6
    assert json.dumps(saved.tables, default=str) == before  # nothing half saved, imports included


@pytest.mark.parametrize("place", PLACES)
async def test_saving_a_shared_bot_works_even_when_it_is_inactive(client, saved, shared_bot, place):
    saved.rows("trigger_channels")[0]["is_active"] = False
    codes = await save_everywhere(client, settings_in(place, shared_bot["id"]))
    assert codes == [201, 200, 201, 200, 200, 200]
    assert json.dumps(saved.rows("nodes")).count(shared_bot["id"]) == 3
    assert json.dumps(saved.rows("standalone_agents")).count(shared_bot["id"]) == 3


@pytest.mark.parametrize("config", [
    {}, {"notification_channel": "slack"}, {"slack_bot_id": ""}, {"slack_bot_id": None},
    {"skill_approval_configs": None, "gate_config": None}, {"skill_approval_configs": {"s": None}, "gate_config": "x"},
    {"skill_approval_configs": []},
])
async def test_unfinished_settings_can_be_saved(fake_db, config):
    await approval_settings.validate_approval_settings(config)


async def test_an_id_the_database_cannot_read_is_no_bot(monkeypatch):
    async def refuses(channel_id):
        raise APIError({"message": f'invalid input syntax for type uuid: "{channel_id}"', "code": "22P02", "hint": None, "details": None})

    monkeypatch.setattr(trigger_channel_dal, "get_channel", refuses)
    assert await channel_manager.get_shared_slack_bot("deleted") is None
    with pytest.raises(WorkflowBuilderError) as err:
        await approval_settings.validate_approval_settings({"slack_bot_id": "deleted"})
    assert err.value.status_code == 400


async def test_a_database_outage_is_not_read_as_a_missing_bot(monkeypatch):
    async def down(channel_id):
        raise APIError({"message": "down", "code": "PGRST002", "hint": None, "details": None})

    monkeypatch.setattr(trigger_channel_dal, "get_channel", down)
    with pytest.raises(APIError):
        await channel_manager.get_shared_slack_bot("x")


# -- leaving the installation --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("place", PLACES)
def test_the_bot_and_channel_do_not_travel(place):
    config = settings_in(place, "chan-sl-1")
    workflow, _ = sanitizer.sanitize_workflow_for_export({"nodes": [{"name": "n", "config": config}]})
    agent, _ = sanitizer.sanitize_agent_for_export({"name": "a", "config": config})
    for out in (workflow, agent):
        assert "chan-sl-1" not in json.dumps(out) and '"C1"' not in json.dumps(out)


# -- the button value ----------------------------------------------------------------------------------------------------

def test_button_values_round_trip():
    key = str(uuid.uuid4())
    assert slack_approval.decode_action_value("workflow_approve", f"{key}|approved") == (key, "approved")
    for value in (None, 5, f"{key}|approved\n", f"{key.upper()}x|approved", f"{key}|rejected"):
        with pytest.raises(ValueError):
            slack_approval.decode_action_value("workflow_approve", value)
