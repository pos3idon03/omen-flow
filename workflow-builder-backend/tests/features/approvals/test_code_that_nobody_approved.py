"""A workflow with code that nobody has approved does not start, and says why. A question that already waits is kept."""

import pytest

from app.features.code_steps import code_hash
from app.features.queue import worker
from app.features.workflow import interrupt_notify, routing_agent, workflow_compiler, workflow_executor, workflow_manager
from app.routes import slack_webhooks
from app.utils.actions_begun import sentence_for_channel
from app.utils.errors import CodeNotApprovedError, text_for_people
from tests.features.approvals.test_an_approval_decides import approval, node, shown_as_it_is, workflow  # noqa: F401
from tests.features.approvals.test_scheduled_runs import scheduled  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import ended
from tests.features.channels.test_failed_runs import reply_job

CODE = "def run(input):\n    return input\n"
SEND = ("send_mail", {"to": "a@example.com"})
WHY = "'Check Totals' has code that nobody has approved yet"


def with_step(**config) -> dict:
    return workflow([node("c", "transformer", "Check Totals", transform_type="code", **config)], ("c", "e"))


def seed_step(fake_db) -> None:
    fake_db.seed("nodes", {
        "id": "n-1", "workflow_id": "wf-1", "node_type": "transformer", "name": "Check Totals",
        "config": {"transform_type": "code", "code": CODE},
    })


@pytest.fixture
def not_approved(monkeypatch):
    """The code of a step was changed just after the answer: only the worker sees it. Returns how to approve it."""
    real = workflow_executor._get_or_compile

    async def refused(workflow_id):
        return await workflow_compiler.compile_workflow(workflow_id, with_step(code=CODE))

    def change():
        monkeypatch.setattr(workflow_executor, "_get_or_compile", refused)
        return lambda: monkeypatch.setattr(workflow_executor, "_get_or_compile", real)

    return change


# -- it does not start -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("config,why", [
    ({"code": CODE}, WHY),
    ({"code": CODE + "#", "approved_code_hash": code_hash(CODE)}, WHY),
    ({"code": "", "approved_code_hash": code_hash("")}, "'Check Totals' has no code yet"),
    ({}, "'Check Totals' has no code yet"),
])
async def test_it_is_not_built(flow, config, why):
    with pytest.raises(CodeNotApprovedError) as refused:
        await flow.compile(with_step(**config))
    said = text_for_people(refused.value)
    assert said.startswith(why) and "then Approve, and save." in said


async def test_approved_code_is_built(flow):
    await flow.compile(with_step(code=CODE, approved_code_hash=code_hash(CODE)))


async def test_a_step_that_only_formats_needs_no_approval(flow):
    await flow.compile(workflow([node("c", "transformer", "Lister", transform_type="list")], ("c", "e")))


async def test_who_starts_it_in_the_chat_reads_why(run, fake_redis, not_approved):
    not_approved()
    result = await worker.run_user_workflow({"job_try": 1}, "r-1", "wf-1", "go", run.thread_id)
    assert result["status"] == "error" and result["detail"].startswith(WHY)


async def test_a_schedule_ends_on_record_with_the_reason(run, scheduled, not_approved):  # noqa: F811
    not_approved()
    result = await ended((await scheduled.due())())
    assert result["status"] == "error" and result["detail"].startswith(WHY)
    assert scheduled.records() == ["error"]


def test_a_channel_reads_a_sentence_without_names():
    said = sentence_for_channel(CodeNotApprovedError("Check Totals", CODE))
    assert "nobody has approved" in said and "Check Totals" not in said


# -- a question that waits -----------------------------------------------------------------------------------------------


async def test_the_reviewer_is_asked_again_and_told_why(flow, answer, team, rows, not_approved):
    await flow.compile(approval(("b", "approved"), ("e", "rejected")))
    team.says("The draft", "Booked.")
    await flow.start()
    approve = not_approved()

    result, first = await answer("approved")

    assert result["status"] == "error" and result["detail"].startswith(WHY)
    [again] = rows("pending")
    assert again["id"] != first["id"] and again["metadata"]["note"].startswith(WHY)
    assert again["description"].startswith(WHY) and "The draft" in again["description"]

    approve()
    assert (await answer("approved"))[0]["status"] == "completed" and team.model.script == []


async def test_the_reason_is_gone_from_a_later_question(flow, answer, team, rows, not_approved):
    await flow.compile(approval(("w", "rejected"), ("e", "approved")))
    team.says("The draft", "Better")
    await flow.start()
    approve = not_approved()
    await answer("approved")
    approve()
    await answer("rejected")
    [later] = rows("pending")
    assert "note" not in later["metadata"]


@pytest.mark.parametrize("decision", ["approved", "rejected"])
async def test_an_answer_is_refused_where_it_is_given_and_the_question_stays(run, rows, client, fake_db, fake_redis, decision):
    await run.start(SEND)
    seed_step(fake_db)
    [asked] = rows()

    refused = await client.post(f"/approvals/{asked['id']}/resolve", json={"decision": decision})

    assert refused.status_code == 400 and refused.json()["detail"].startswith(WHY)
    assert rows() == [asked] and asked["status"] == "pending" and fake_redis.jobs == []
    fake_db.rows("nodes")[0]["config"]["approved_code_hash"] = code_hash(CODE)
    assert (await client.post(f"/approvals/{asked['id']}/resolve", json={"decision": decision})).status_code == 200


async def test_the_buttons_in_slack_say_it_too_and_stay(run, rows, fake_db, fake_redis):
    await run.start(SEND)
    seed_step(fake_db)
    said, replaces = await slack_webhooks._record_answer(rows()[0]["id"], "approved", "U9", "chan-sl-1")
    assert said.startswith(WHY) and not replaces
    assert rows()[0]["status"] == "pending" and fake_redis.jobs == []


async def test_who_may_not_answer_does_not_read_about_the_code(run, rows, client, fake_db, as_role):
    await run.start(SEND)
    seed_step(fake_db)
    as_role("Viewer")
    refused = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert refused.status_code == 403 and "Check Totals" not in refused.text


async def test_a_workflow_that_cannot_be_read_blocks_no_answer(run, rows, fake_db, monkeypatch, answer):
    await run.start(SEND)

    async def down(workflow_id):
        raise ConnectionError("down")

    monkeypatch.setattr(workflow_manager, "get_manifest", down)
    result, _ = await answer("approved")
    assert result["status"] == "completed"


async def test_a_question_in_a_channel_is_shown_again_before_a_message_answers_it(
    slack, fake_redis, fake_db, slack_channel, sender_question, monkeypatch,
):
    """What the sender writes next may be about something else."""
    sender_question(sender_key="C1:1.0:U9")
    given = []

    async def refuse(*args, **kwargs):
        raise CodeNotApprovedError("Check Totals", CODE)

    async def resume(workflow_id, thread_id, message, **kwargs):
        given.append(message)
        return {"response": "Done", "thread_id": thread_id}

    monkeypatch.setattr(routing_agent.workflow_executor, "resume_workflow", refuse)
    await reply_job(slack, fake_redis, ts="1.5", text="Monday")
    assert "nobody has approved" in slack.sent[-1].text and "not used" in slack.sent[-1].text
    assert "Check Totals" not in slack.sent[-1].text and fake_db.rows("pending_interrupts")[0]["resolved"] is False

    monkeypatch.setattr(routing_agent.workflow_executor, "resume_workflow", resume)
    result = await reply_job(slack, fake_redis, ts="1.6", text="What is the weather?")
    assert result["status"] == "asked_again" and given == []
    assert "Please provide additional information." in slack.sent[-1].text

    await reply_job(slack, fake_redis, ts="1.7", text="Monday")
    assert given == ["Monday"]


@pytest.mark.parametrize("text,counts", [("x", True), ("x" * 100_000, False)])
async def test_an_action_shown_again_can_be_approved_only_when_all_of_it_was_shown(slack, fake_db, slack_channel, sender_question, text, counts):
    row = sender_question(sender_key="C1:1.0:U9")
    await interrupt_notify.reopen(row["id"])
    [stored] = fake_db.rows("pending_interrupts")
    assert stored["interrupt_prompt"] == interrupt_notify.SHOW_AGAIN
    action = {"interrupt_type": "guard", "tool_name": "send_mail", "tool_args": {"text": text}, "interrupt_prompt": "Send it?"}
    await interrupt_notify.ask(slack_channel, "slack", dict(stored), action, {"slack_channel": "C1", "thread_ts": "1.0"})
    assert slack.sent and stored["interrupt_prompt"] != interrupt_notify.SHOW_AGAIN
    assert bool(stored["interrupt_prompt"]) is counts
