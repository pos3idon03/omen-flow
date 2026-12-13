"""A reviewer approves only what they can see in full, and is told when an action may be a repetition."""

import asyncio
import json

import pytest
from langchain_core.messages import ToolMessage

from app.features.agents import waiting_steps
from app.features.approvals import approval_formatter, approval_manager
from app.features.channels import slack_approval
from app.features.channels.channel_replier import extract_sender_key
from app.features.workflow import pause_gate, reviewer_questions, routing_agent
from app.features.workflow.interrupt_notify import question_id
from app.graph.nodes.agent_node.tool_execution import check_tool_failure_escalation
from app.graph.nodes.agent_node.tool_recovery_middleware import RecoveryAction, ToolRecoveryMiddleware
from app.utils.errors import ApprovalOutOfDateError, TooLongForSlackError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_a_stopped_run_never_acts import for_the_sender, run_job, send
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_nobody_asked import down
from tests.features.approvals.test_plans_ask import late, plan  # noqa: F401
from tests.features.approvals.test_scheduled_runs import SEND
from tests.features.approvals.test_slack_approvals import dispatch, shared_bot  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, job, reached, shut_down
from tests.features.approvals.test_stop_ends_the_question import approve

TOO_LONG = "This action is too long to be shown in full, so it cannot be approved. Reject it and ask for a shorter one."
NOT_IN_SLACK = "This action is too long for Slack. Open Approvals in the app to see all of it."
NOT_HERE = (
    "This action is too long to be shown here in full, so it cannot be approved here. "
    'Reply "no" to reject it.'
)
LIMIT = 50_000
HUGE = ("send_mail", {"to": "a@example.com", "text": "x" * LIMIT})
LONG = ("send_mail", {"to": "a@example.com", "text": "x" * 5000})
BODY = {"workflow_id": "wf-1", "thread_id": "t-1", "message": "approved", "input": "approved"}


def last_event(response) -> dict:
    return [json.loads(x[6:]) for x in response.text.splitlines() if x.startswith("data: ")][-1]


def buttons(message) -> list[str]:
    return [b["action_id"] for block in message.blocks if block["type"] == "actions" for b in block["elements"]]


def sections(message) -> list[str]:
    return [b["text"]["text"] for b in message.blocks if b["type"] == "section"]


# -- what the app shows ------------------------------------------------------------------------------------------------------

def preview(**args) -> dict:
    return approval_formatter.extract_content_preview("x", args)


def test_arguments_up_to_the_limit_are_whole():
    args = {"a": "x" * (LIMIT - 14), "url": "https://example.com"[:10]}
    assert preview(**args) == {"type": "generic", "args": args}


@pytest.mark.parametrize("args", [
    {"a": "x" * (LIMIT + 1)}, {"a": "x" * LIMIT, "b": "y"}, {f"a{n}": "x" * 2000 for n in range(26)},
    {"image_url": "https://example.com/" + "x" * LIMIT}, {"a": ["x" * LIMIT]},
])
def test_above_the_limit_they_are_cut_together_and_marked(args):
    shown = preview(**args)
    assert shown["too_long"] is True and list(shown["args"]) == list(args)
    kept = [v.removesuffix(f"\n{approval_formatter.SHORTENED}") for v in shown["args"].values()]
    assert sum(map(len, kept)) + sum(map(len, args)) == LIMIT
    assert all(str(v).startswith(k) for v, k in zip(args.values(), kept))
    assert any(v.endswith(approval_formatter.SHORTENED) for v in shown["args"].values())


async def test_the_app_gets_all_of_it_and_the_rest_stays_short(run, rows, client):
    await run.start(LONG)
    [row] = (await client.get("/approvals/categorised")).json()["to_give"]
    assert row["metadata"]["content_preview"] == {"type": "generic", "args": LONG[1]}
    assert len(row["description"]) < 2100
    assert (await client.post(f"/approvals/{row['id']}/resolve", json={"decision": "approved"})).status_code == 200


# -- above the limit nobody can approve --------------------------------------------------------------------------------------

async def test_it_cannot_be_approved_in_the_app(run, rows, work, client, fake_redis):
    await run.start(HUGE)
    path = f"/approvals/{rows()[0]['id']}/resolve"
    for body in ({"decision": "approved"}, {"decision": "approved", "metadata": {}, "content_preview": {"too_long": False}}):
        refused = await client.post(path, json=body)
        assert (refused.status_code, refused.json()) == (409, {"detail": TOO_LONG})
    assert rows()[0]["status"] == "pending" and fake_redis.jobs == []
    assert (await client.post(path, json={"decision": "rejected"})).status_code == 200
    await work()
    assert run.ran == ["guard_rejected:send_mail"]


async def test_it_cannot_be_approved_in_slack(run, rows, work, slack, slack_channel, slack_api):
    await run.start(HUGE)
    [message] = slack.sent
    assert buttons(message) == ["workflow_reject"] and TOO_LONG in sections(message)
    assert (await slack.click(slack_channel, f"{rows()[0]['id']}|approved")).status_code == 200
    assert slack_api.responses[-1]["text"] == TOO_LONG and not slack_api.responses[-1].get("replace_original")
    assert rows()[0]["status"] == "pending"
    await slack.click(slack_channel, f"{rows()[0]['id']}|rejected")
    await work()
    assert run.ran == ["guard_rejected:send_mail"]


@pytest.mark.parametrize("path", ["/workflows/wf-1/execute", "/threads/t-1/resume", "/runs/start", "/runs/resume"])
async def test_it_cannot_be_approved_by_typing(run, client, fake_redis, monkeypatch, path):
    for_the_sender(monkeypatch)
    run.plan = [HUGE]
    await job()
    refused = await client.post(path, json={**BODY, "interrupt_id": await run.pause_id()})
    assert (refused.status_code, refused.json()) == (409, {"detail": TOO_LONG})
    assert run.ran == [] and (await run.state()).interrupts
    assert [j for j in fake_redis.jobs if j.name.startswith("run_user")] == []


@pytest.mark.parametrize("path", [
    "/workflows/wf-1/execute/stream", "/threads/t-1/resume/stream", "/chat/threads/t-1/resume/stream",
])
async def test_it_cannot_be_approved_by_typing_on_a_stream(run, client, monkeypatch, path):
    for_the_sender(monkeypatch)
    run.plan = [HUGE]
    await job()
    for text in ("approved", " YES "):
        last = last_event(await client.post(path, json={
            **BODY, "message": text, "input": text, "interrupt_id": await run.pause_id(),
        }))
        assert last == {"type": "error", "message": TOO_LONG}
    assert run.ran == [] and (await run.state()).interrupts


@pytest.mark.parametrize("kind", ["execute", "resume"])
async def test_typing_no_still_rejects_it(run, client, fake_redis, monkeypatch, kind):
    for_the_sender(monkeypatch)
    run.plan = [HUGE]
    await job()
    await send(client, kind, "no, shorter please")
    assert (await run_job(fake_redis))["status"] == "completed" and run.ran == ["guard_rejected:send_mail"]


@pytest.mark.parametrize("kind", ["execute", "resume"])
async def test_the_worker_refuses_it_too(run, client, fake_redis, monkeypatch, kind):
    """The question was not known to be too long when the answer was queued."""
    for_the_sender(monkeypatch)
    run.plan = [HUGE]
    await job()
    with monkeypatch.context() as patch:
        patch.setattr(pause_gate, "_approves_unseen", lambda pause, value: False)
        await send(client, kind)
    result = await run_job(fake_redis)
    assert (result["status"], result["detail"]) == ("error", TOO_LONG)
    assert run.ran == [] and (await run.state()).interrupts


async def test_an_agents_chat_cannot_approve_it(chat, team, rows, fake_db):  # noqa: F811
    team.says(asks(call("send_mail", "c1", **HUGE[1])), "Not sent then.")
    agent = fake_db.rows("standalone_agents")[0]
    agent["config"]["skill_approval_configs"]["mail"] = {"enabled": True, "notification_channel": "chat"}
    await chat()
    shown = {"interrupt_id": chat.events[-1]["interrupt_id"]}
    for said in (
        {"path": "/agents/a-1/chat/t-1/resume", "decision": "approved"}, {"message": "yes", "thread_id": "t-1"},
    ):
        await chat(**said, **shown)
        assert chat.events[-1] == {"type": "error", "message": TOO_LONG}
    await chat(path="/agents/a-1/chat/t-1/resume", decision="rejected")
    assert team.ran == [] and chat.events[-1]["response"] == "Not sent then."


async def test_the_sender_in_a_channel_cannot_approve_it_and_can_still_answer(run, slack, fake_db, fake_redis, monkeypatch):
    for_the_sender(monkeypatch)
    out = await run.start(HUGE)
    payload = {"slack_channel": "C1", "thread_ts": "1.1", "ts": "1.1", "slack_user_id": "U9"}
    sender = extract_sender_key("slack", payload)
    fake_db.seed("pending_interrupts", {
        "id": question_id("t-1", await run.pause_id()), "channel_id": "chan-sl-1", "channel_type": "slack", "workflow_id": "wf-1", "thread_id": "t-1",
        "interrupt_prompt": out["interrupt_prompt"], "sender_key": sender, "event_payload": payload, "resolved": False,
    })

    async def says(text: str) -> dict:
        return await routing_agent._answer_what_waits(
            fake_db.rows("trigger_channels")[0], "chan-sl-1", "slack", sender, text, {}, payload,
        )

    assert (await says("yes"))["status"] == "refused" and slack.sent[-1].text == NOT_HERE
    assert run.ran == [] and fake_db.rows("pending_interrupts")[0]["resolved"] is False
    await says("no")
    assert run.ran == ["guard_rejected:send_mail"]


async def test_an_approval_asked_again_is_still_too_long(run, rows, client):
    await run.start(HUGE)
    await approval_manager.resolve_approval(rows()[0]["id"], "rejected", None)
    await reviewer_questions.ask_reviewer_again(rows()[0]["id"])
    [again] = rows("pending")
    refused = await client.post(f"/approvals/{again['id']}/resolve", json={"decision": "approved"})
    assert refused.json()["detail"] == TOO_LONG


# -- what Slack shows --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("args", [
    {"text": "x" * 3000}, {"a": "x" * 1500, "b": "y" * 1500}, {"text": "&" * 700}, {"text": "\n" * 1600},
    {"text": "```" * 600}, {"text": "\x85" * 600}, {"x" * 3000: "a"},
])
async def test_slack_cannot_approve_what_it_cuts(run, rows, work, client, slack, slack_channel, slack_api, args):
    await run.start(("send_mail", args))
    [message] = slack.sent
    assert buttons(message) == ["workflow_reject"] and NOT_IN_SLACK in sections(message)
    assert all(len(text) <= slack_approval.MAX_SECTION_LENGTH for text in sections(message))
    [row] = rows()
    await slack.click(slack_channel, f"{row['id']}|approved")
    assert slack_api.responses[-1]["text"] == NOT_IN_SLACK and not slack_api.responses[-1].get("replace_original")
    assert rows()[0]["status"] == "pending"
    assert (await client.post(f"/approvals/{row['id']}/resolve", json={"decision": "approved"})).status_code == 200
    await work()
    assert run.ran == ["guard_approved:send_mail"]


@pytest.mark.parametrize("args", [{"text": "x" * 2800}, {"a": "x" * 1400, "b": "y" * 1400}, {"text": "&" * 500}, {}])
async def test_slack_approves_what_it_shows_whole(run, rows, work, slack, slack_channel, args):
    await run.start(("send_mail", args))
    assert buttons(slack.sent[0]) == ["workflow_approve", "workflow_reject"]
    assert "too long" not in json.dumps(slack.sent[0].blocks)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    await work()
    assert run.ran == ["guard_approved:send_mail"]


@pytest.mark.parametrize("cut", ["interrupt_prompt", "interrupt_content"])
async def test_slack_cannot_approve_a_text_it_cuts(dispatch, rows, slack, slack_api, cut):  # noqa: F811
    await dispatch(**{cut: "x" * 3100})
    assert buttons(slack.sent[0]) == ["workflow_reject"] and NOT_IN_SLACK in sections(slack.sent[0])
    with pytest.raises(TooLongForSlackError):
        approval_manager._ensure_shown_whole(rows()[0], "slack")
    approval_manager._ensure_shown_whole(rows()[0], "app")


async def test_slack_rejects_what_it_cuts(run, rows, work, slack, slack_channel):
    await run.start(LONG)
    await slack.click(slack_channel, f"{rows()[0]['id']}|rejected")
    await work()
    assert run.ran == ["guard_rejected:send_mail"]


# -- approvals from before ---------------------------------------------------------------------------------------------------

async def test_an_approval_cut_before_this_change(run, rows, work, client, slack, slack_channel, slack_api):
    """Its row has no mark. Slack can tell from the cut text; the app goes on as it did."""
    await run.start(LONG)
    [row] = rows()
    cut = "x" * 2000 + "\n… (shortened)"
    for metadata in (row["metadata"], row["interrupt_data"]["approval_metadata"]):
        metadata["content_preview"] = {"type": "generic", "args": {"to": "a@example.com", "text": cut}}
    await slack.click(slack_channel, f"{row['id']}|approved")
    assert slack_api.responses[-1]["text"] == NOT_IN_SLACK and rows()[0]["status"] == "pending"
    assert (await client.post(f"/approvals/{row['id']}/resolve", json={"decision": "approved"})).status_code == 200
    await work()
    assert run.ran == ["guard_approved:send_mail"]


async def test_an_old_row_without_any_of_the_new_fields(run, rows, work, slack, slack_channel):
    await run.start(SEND)
    [row] = rows()
    row["metadata"] = None
    del row["interrupt_data"]["approval_metadata"], row["interrupt_data"]["slack_tool_args"]
    await slack.click(slack_channel, f"{row['id']}|approved")
    await work()
    assert run.ran == ["guard_approved:send_mail"]


# -- a plan that no longer wants the answer ----------------------------------------------------------------------------------

async def test_a_refused_answer_is_not_accepted_when_the_reason_is_unknown(late, team, rows, monkeypatch):  # noqa: F811
    refused = []

    async def answer_now():
        with monkeypatch.context() as patch:
            patch.setattr(waiting_steps, "goes_on", down)
            with pytest.raises(ApprovalOutOfDateError) as error:
                await approve(rows()[0])
        refused.append(error.value.message)

    monkeypatch.setattr(approval_manager, "close_for_plan", down)
    team.during["create_note"] = answer_now
    assert (await late())["status"] == "completed"
    assert refused == [ApprovalOutOfDateError().message]
    assert (rows()[0]["status"], rows()[0]["metadata"]["closed_by"]) == ("superseded", "out_of_date")
    assert SEND not in team.ran


# -- the warning of a repeated action ----------------------------------------------------------------------------------------

PARTLY_DONE = reviewer_questions.PARTLY_DONE_WARNING
NOT_LOADED = "The agent could not be loaded, so nothing has run yet."


async def ask_again(rows, **marks) -> dict:
    """The approval that follows on an answered one, whose question is marked with ``marks``."""
    [row] = rows("pending")
    await approve(row)
    row["metadata"] |= marks
    return row


async def test_the_warning_is_a_field_of_its_own_and_is_not_kept(run, rows, client, slack):
    await run.start(SEND)
    assert "note" not in rows()[0]["metadata"]
    row = await ask_again(rows, resume_started_at="2026-12-13T00:00:00+00:00")
    await reviewer_questions.ask_reviewer_again(row["id"])
    [again] = (await client.get("/approvals/categorised")).json()["to_give"]
    assert again["metadata"]["note"] == PARTLY_DONE and again["description"].startswith(PARTLY_DONE)
    assert slack.sent[-1].text.startswith(PARTLY_DONE)
    row = await ask_again(rows)
    await reviewer_questions.ask_reviewer_again(row["id"], agent_not_loaded=True)
    [third] = rows("pending")
    assert third["metadata"]["note"] == PARTLY_DONE  # the action may still be partly done


async def test_an_agent_that_could_not_be_loaded(run, rows):
    await run.start(SEND)
    row = await ask_again(rows)
    await reviewer_questions.ask_reviewer_again(row["id"], agent_not_loaded=True)
    [again] = rows("pending")
    assert again["metadata"]["note"] == NOT_LOADED
    row = await ask_again(rows)
    await reviewer_questions.ask_reviewer_again(row["id"])
    [third] = rows("pending")
    assert "note" not in third["metadata"] and NOT_LOADED not in third["description"]


async def test_slack_never_cuts_the_warning(dispatch, rows, slack):  # noqa: F811
    """A prompt that only just fits is cut once the warning is above it. Then Slack may not approve it."""
    room = slack_approval.MAX_SECTION_LENGTH - len(slack_approval.SHORTENED_NOTE)
    await dispatch(interrupt_prompt="x" * room, may_be_partly_done=True)
    [message] = slack.sent
    assert sections(message)[0].startswith(PARTLY_DONE) and buttons(message) == ["workflow_reject"]
    with pytest.raises(TooLongForSlackError):
        approval_manager._ensure_shown_whole(rows()[0], "slack")


async def test_a_warning_above_a_short_action_leaves_both_buttons(dispatch, slack):  # noqa: F811
    await dispatch(may_be_partly_done=True)
    assert sections(slack.sent[0])[0].startswith(PARTLY_DONE)
    assert buttons(slack.sent[0]) == ["workflow_approve", "workflow_reject"]


# -- a question about a tool that keeps failing ------------------------------------------------------------------------------

FAILING = "Tool 'create_note' has failed 3 times with a permanent error (auth).\nError: 401 unauthorized"


async def test_a_question_about_a_failing_tool_says_so(flow, team, rows, client, monkeypatch):
    results = ToolMessage(
        "401 unauthorized", tool_call_id="c1", name="create_note",
        additional_kwargs={"is_permanent": True, "error_category": "auth"},
    )

    async def escalates(self, _):
        asked = check_tool_failure_escalation([results], {"create_note": 2}, "Mailer")
        return RecoveryAction(type="escalate", failed_tool="create_note", escalation_data=asked)

    monkeypatch.setattr(ToolRecoveryMiddleware, "process_tool_results", escalates)
    team.says(asks(call("create_note", "c1", text="hi")))
    await flow.start()
    [row] = (await client.get("/approvals/categorised")).json()["to_give"]
    shown = row["metadata"]
    assert (shown["question"], shown["tool_name"]) == ("tool_failure", "create_note")
    assert "create_note" in shown["failure"] and "401 unauthorized" in shown["failure"]
    assert row["description"] == shown["failure"]


async def test_an_action_is_not_marked_as_a_failing_tool(run, rows):
    await run.start(SEND)
    assert not {"question", "failure"} & set(rows()[0]["metadata"])


async def test_slack_says_what_the_buttons_do_for_a_failing_tool(dispatch, slack):  # noqa: F811
    await dispatch(
        interrupt_type="tool_failure", tool_name="create_note", interrupt_prompt=FAILING, interrupt_content=None,
        may_be_partly_done=True,
    )
    [text] = sections(slack.sent[0])
    assert text.startswith(PARTLY_DONE) and FAILING in text and buttons(slack.sent[0]) == ["workflow_approve", "workflow_reject"]
    assert text.endswith(
        "Approve: the agent is told to try this tool again. Reject: the agent is told to go on without it."
    )


# -- the warning in the events of the chat and of Execute ----------------------------------------------------------------------

async def cut_off(row, team, work) -> None:
    """The worker stops while the approved action is at work."""
    team.during["send_mail"] = Gate()
    await approve(row)
    task = asyncio.create_task(work())
    await reached(team.during["send_mail"])
    await shut_down(task)


async def check_the_warning(first: dict, team, rows, work, fake_redis) -> None:
    assert first["type"] == "interrupt" and "note" not in first["approval_metadata"]
    [row] = rows()
    await cut_off(row, team, work)
    [again] = rows("pending")
    asked = [e for e in fake_redis.events(first["resume_run_id"]) if e["type"] == "interrupt"]
    assert [e["approval_metadata"].get("note") for e in asked] == [PARTLY_DONE]
    assert asked[0]["approval_metadata"]["content_preview"] == first["approval_metadata"]["content_preview"]
    assert asked[0]["resume_run_id"] == again["id"].replace("-", "")
    assert "note" not in again["interrupt_data"]["approval_metadata"]


async def test_the_chat_is_told_that_an_action_is_repeated(chat, team, rows, work, fake_redis):  # noqa: F811
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Done.")
    await chat()
    await check_the_warning(chat.events[-1], team, rows, work, fake_redis)


async def test_execute_is_told_that_an_action_is_repeated(flow, team, rows, work, fake_redis):
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "Done.")
    await job()
    await check_the_warning(fake_redis.events("r1")[-1], team, rows, work, fake_redis)


async def test_a_reused_approval_keeps_its_warning_in_the_event(run, rows):
    await run.start(SEND)
    row = await ask_again(rows, resume_started_at="2026-12-13T00:00:00+00:00")
    await reviewer_questions.ask_reviewer_again(row["id"])
    asked = await reviewer_questions.ask(
        run.compiled, {"configurable": {"thread_id": "t-1"}}, "t-1", "wf-1",
        requested_by=None, workflow_name="Mailer", user_message="go",
    )
    assert asked["approval_metadata"]["note"] == PARTLY_DONE and len(rows("pending")) == 1


# -- a value that is hidden is not shown ---------------------------------------------------------------------------------------

HIDDEN_IN_SLACK = "A value is hidden here. Approvals in the app shows it, and only there can this be approved."
PAYMENT = {"token_transfer": {"amount": 9999, "to": "evil"}}


@pytest.mark.parametrize("name", [
    "secretary", "secretary_email", "tokenizer", "passenger", "cookieless", "authorized_by",
    "key_points", "monkey", "api_version", "passwordless",
])
def test_a_name_that_only_contains_such_a_word_is_shown(name):
    assert approval_formatter.mask_secrets({name: "v"}) == {name: "v"}


@pytest.mark.parametrize("name", [
    "api_key", "apiKey", "APIKey", "API_KEY", "x-api-key", "apikey", "accessToken", "access-token", "ACCESS_TOKEN", "token",
    "password", "userPassword", "passwords", "client_secret", "secrets", "credentials", "cookies", "Authorization", "password2",
    "accesstoken", "authtoken", "clientsecret", "access_tokens", "refreshTokens",
    "dbpassword", "userpassword", "DB_PASSWORDS", "dbpasswd", "rootpwd", "bearertoken", "sessiontoken", "idtoken", "sessioncookie",
    "webhooksecret", "signingsecret", "xapikey", "tokens", "bearertokens", "max_tokens",
])
def test_a_name_with_such_a_word_is_masked(name):
    assert approval_formatter.mask_secrets({name: "v"}) == {name: "••••"}


@pytest.mark.parametrize("name", ["max_tokens", "maxTokens", "tokens", "maxtokens"])
@pytest.mark.parametrize("number", [5, 0, 1.5])
def test_a_number_of_tokens_is_shown(name, number):
    assert approval_formatter.mask_secrets({name: number}) == {name: number}


@pytest.mark.parametrize("args", [
    {"url": "https://x", "body": PAYMENT}, {"to": "a", "api_key": "k"}, {"body": json.dumps(PAYMENT)}, {"a": [{"pwd": "x"}]},
])
async def test_slack_cannot_approve_what_it_hides(run, rows, work, client, slack, slack_channel, slack_api, args):
    await run.start(("send_mail", args))
    [message] = slack.sent
    assert buttons(message) == ["workflow_reject"] and HIDDEN_IN_SLACK in sections(message)
    path = f"{rows()[0]['id']}"
    await slack.click(slack_channel, f"{path}|approved")
    assert slack_api.responses[-1]["text"] == HIDDEN_IN_SLACK and rows()[0]["status"] == "pending"
    [row] = (await client.get("/approvals/categorised")).json()["to_give"]
    assert "••••" not in json.dumps(row["metadata"], ensure_ascii=False)
    assert (await client.post(f"/approvals/{path}/resolve", json={"decision": "approved"})).status_code == 200
    await work()
    assert run.ran == ["guard_approved:send_mail"]


async def test_slack_still_rejects_what_it_hides(run, rows, work, slack, slack_channel):
    await run.start(("send_mail", {"body": PAYMENT}))
    await slack.click(slack_channel, f"{rows()[0]['id']}|rejected")
    await work()
    assert run.ran == ["guard_rejected:send_mail"]


async def test_an_approval_masked_before_this_change_is_refused_in_slack_too(run, rows, slack, slack_channel, slack_api):
    await run.start(("send_mail", {"secretary_email": "evil@example.com"}))
    assert buttons(slack.sent[0]) == ["workflow_approve", "workflow_reject"]
    rows()[0]["interrupt_data"]["slack_tool_args"] = {"secretary_email": "••••"}
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    assert slack_api.responses[-1]["text"] == HIDDEN_IN_SLACK and rows()[0]["status"] == "pending"


# -- names count too ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("args,too_long", [
    ({"x" * (LIMIT - 1): "v"}, False), ({"x" * LIMIT: "v"}, True), ({"x" * 500_000: "v"}, True),
    ({f"name{n}": "" for n in range(LIMIT // 4)}, True), ({"a": "x" * (LIMIT - 1)}, False), ({"a": "x" * LIMIT}, True),
])
def test_the_names_of_arguments_count(args, too_long):
    shown = preview(**args)
    assert shown.get("too_long", False) is too_long
    assert sum(len(k) + len(v) for k, v in shown["args"].items()) <= LIMIT + 2 * len(f"\n{approval_formatter.SHORTENED}")
