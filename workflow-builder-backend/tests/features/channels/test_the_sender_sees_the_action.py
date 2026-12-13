"""A guard that the sender answers in Slack or Telegram shows what will run before anyone can say yes."""

import pytest

from app.dal import pending_interrupt_dal
from app.features.channels import channel_replier
from app.features.channels.channel_replier import extract_sender_key
from app.features.workflow import (
    channel_liaison_flow,
    interrupt_notify,
    reviewer_questions,
    routing_agent,
    run_origin,
    workflow_executor,
)
from app.utils.errors import ReviewerRequiredError
from tests.features.approvals import conftest as approvals
from tests.features.approvals.conftest import rows, run, work  # noqa: F401
from tests.features.channels.test_failed_runs import telegram_wire  # noqa: F401

TOO_LONG = (
    "This action is too long to be shown here in full, so it cannot be approved here. "
    'Reply "no" to reject it.'
)
SLACK_PAYLOAD = {"slack_channel": "C1", "thread_ts": "1.1", "ts": "1.1", "slack_user_id": "U9"}
TELEGRAM_PAYLOAD = {"chat_id": "1001", "chat_type": "private", "from_id": "1001", "message_id": "7"}
APPROVED, REJECTED = ["guard_approved:send_mail"], ["guard_rejected:send_mail"]


def shown(post: dict) -> str:
    """All that a message shows, as it was sent."""
    if "blocks" not in post:
        return post["text"]
    return "\n".join(b["text"]["text"] for b in post["blocks"] if b["type"] == "section")


class Conversation:
    """A sender who starts the workflow in a channel, and answers there. ``posts`` is what they were sent."""

    def __init__(self, channel: dict, kind: str, payload: dict, wire, run) -> None:  # noqa: F811
        self.channel, self.kind, self.payload, self.wire, self.run = channel, kind, payload, wire, run
        self.key = extract_sender_key(kind, payload)

    @property
    def posts(self) -> list[dict]:
        return self.wire.posts

    async def starts(self, **args) -> str:
        self.run.plan = [("send_mail", args)]
        await channel_liaison_flow._execute_selected(
            self.channel, self.channel["id"], self.kind, self.key, "wf-1", self.payload, None,
        )
        return shown(self.posts[-1])

    async def says(self, text: str) -> str:
        out = await routing_agent.route_incoming_message(self.channel["id"], self.kind, text, {}, self.payload)
        return out["status"]


@pytest.fixture(params=["slack", "telegram"])
def talk(request, run, monkeypatch):  # noqa: F811
    monkeypatch.setattr(approvals, "IN_SLACK", {"notification_channel": "chat"})
    if request.param == "slack":
        api = request.getfixturevalue("slack_api")
        return Conversation(request.getfixturevalue("slack_channel"), "slack", SLACK_PAYLOAD, api, run)
    wire = request.getfixturevalue("telegram_wire")
    return Conversation(request.getfixturevalue("telegram_channel"), "telegram", TELEGRAM_PAYLOAD, wire, run)


async def test_the_question_shows_the_tool_and_all_arguments(talk, run):  # noqa: F811
    text = await talk.starts(to="a@example.com", text="Hello\nto: b@example.com")
    assert len(talk.posts) == 1 and "Tool: send_mail" in text.splitlines()
    assert '"to": "a@example.com"\n"text": "Hello\\nto: b@example.com"' in text
    assert "too long" not in text
    assert await talk.says("yes") == "resumed" and run.ran == APPROVED


async def test_an_action_without_arguments_says_so(talk, run):  # noqa: F811
    assert "No arguments." in await talk.starts()
    assert await talk.says("yes") == "resumed" and run.ran == APPROVED


async def test_nothing_in_it_is_hidden(talk):
    """Nor can it be read as markup or as another line."""
    hidden = [0x202E, 0x200B, 0x2028, 0xE0041, 0xA0, 0x3164, 0xFE0F, 0x2800, 0x07]
    text = await talk.starts(text="|".join(map(chr, hidden)), to="*x* <@U1> ``` &")
    seen = r"@u202e|@u200b|@u2028|@udb40@udc41|@u00a0|@u3164|@ufe0f|@u2800|@u0007".replace("@", chr(92))
    assert seen in text
    if talk.kind == "slack":
        assert "*x* &lt;@U1&gt;" in text and text.count("```") == 2
        assert all(b["text"]["verbatim"] is True for b in talk.posts[-1]["blocks"])
    else:
        assert "*x* <@U1> ``` &" in text and "parse_mode" not in talk.posts[-1]


async def test_secrets_are_masked_as_for_reviewers_in_slack(talk):
    text = await talk.starts(headers={"Authorization": "Bearer s4cret"}, api_key="s5cret", to="a")
    assert "s4cret" not in text and "s5cret" not in text and '"api_key": "••••"' in text

    assert 'Hidden here: "Authorization", "api_key".' in text


HIDDEN = 'A part of this action is hidden here, so it cannot be approved here. Reply "no" to reject it.'


async def test_one_hidden_value_is_named_and_can_be_approved(talk, run):  # noqa: F811
    text = await talk.starts(to="a", api_key="s5cret")
    assert 'Hidden here: "api_key".' in text.splitlines()
    assert await talk.says("yes") == "resumed" and run.ran == APPROVED


async def test_nothing_hidden_is_not_mentioned(talk):
    assert "Hidden here" not in await talk.starts(secretary_email="a@example.com", max_tokens=5)


@pytest.mark.parametrize("args", [
    {"body": {"token_transfer": {"amount": 9999, "to": "evil"}}}, {"token": ["evil"]}, {"token": '{"to": "evil"}'},
    {"body": '{"token": {"to": "evil"}}'}, {"token": " [1"},
    {"body": '{"to":"evil","amount":9999,"to":"ok","amount":1,"token":"x"}'}, {"body": {"a": ['{"to": "evil", "to": "ok", "token": "x"}']}},
])
async def test_a_hidden_object_or_list_counts_as_not_shown(talk, run, args):  # noqa: F811
    text = await talk.starts(url="https://x", **args)
    assert "evil" not in text and "Hidden here: " in text and text.endswith(HIDDEN)
    for _ in range(2):
        assert await talk.says("yes") == "refused" and run.ran == [] and talk.posts[-1]["text"] == HIDDEN
    assert await talk.says("no") == "resumed" and run.ran == REJECTED


async def test_a_question_masked_before_this_change_is_not_approved(talk, run, monkeypatch):  # noqa: F811
    """Nothing says whether its mask hides one value or many."""
    monkeypatch.setattr(reviewer_questions, "_PAUSE_KEYS", tuple(k for k in reviewer_questions._PAUSE_KEYS if k != "hidden_args"))
    await talk.starts(api_key="s5cret")
    assert await talk.says("yes") == "refused" and run.ran == []


# -- the limits of one message -----------------------------------------------------------------------------------------------

TOO_LONG_FOR = {
    "slack": [{"text": "x" * 3000}, {"text": "&" * 650}, {"text": "\n" * 1600}, {f"a{n}": "x" * 400 for n in range(9)}],
    "telegram": [
        {"text": "x" * 4000}, {"text": "\U0001f600" * 2000}, {"text": "\n" * 2000}, {f"a{n}": "x" * 400 for n in range(11)},
    ],
}
FITS = {"slack": [{"text": "x" * 2800}], "telegram": [{"text": "x" * 3800}, {"text": "&" * 3800}, {"text": "\U0001f600" * 1900}]}


async def test_what_does_not_fit_cannot_be_approved_there(talk, run, fake_db):  # noqa: F811
    for args in TOO_LONG_FOR[talk.kind]:
        run.ran.clear()
        before = len(talk.posts)
        text = await talk.starts(**args)
        assert len(talk.posts) == before + 1 and text.endswith(TOO_LONG) and "(shortened)" in text
        for answer in ("yes", " Approved "):
            assert await talk.says(answer) == "refused" and run.ran == []
            assert talk.posts[-1]["text"] == TOO_LONG
        assert await talk.says("no") == "resumed" and run.ran == REJECTED


async def test_what_just_fits_can_be_approved(talk, run):  # noqa: F811
    for args in FITS[talk.kind]:
        run.ran.clear()
        text = await talk.starts(**args)
        assert "too long" not in text and "shortened" not in text
        assert await talk.says("yes") == "resumed" and run.ran == APPROVED


async def test_no_message_is_above_the_limit_of_its_channel(talk):
    for args in TOO_LONG_FOR[talk.kind] + FITS[talk.kind]:
        await talk.starts(**args)
        await talk.says("no")
    for post in talk.posts:
        if talk.kind == "slack":
            assert all(len(b["text"]["text"]) <= 3000 for b in post.get("blocks", []))
        else:
            assert len(post["text"].encode("utf-16-le")) // 2 <= 4096


# -- the decision comes from what is stored ------------------------------------------------------------------------------------

async def test_stop_ends_a_question_that_is_too_long(talk, run, client):  # noqa: F811
    await talk.starts(text="x" * 5000)
    thread = run.compiled.checkpointer.storage.keys()
    [thread_id] = [t for t in thread if t.startswith("trigger_")]
    assert (await client.post(f"/threads/{thread_id}/terminate")).json()["terminated"]
    assert run.ran == [] and not (await run.compiled.aget_state({"configurable": {"thread_id": thread_id}})).interrupts


async def test_yes_to_an_action_that_was_not_delivered_shows_it_instead(talk, run, monkeypatch):  # noqa: F811
    async def lost(*args, **kwargs):
        return False

    with monkeypatch.context() as patch:
        patch.setattr(channel_replier, "send_channel_message", lost)
        run.plan = [("send_mail", {"to": "a@example.com"})]
        await channel_liaison_flow._execute_selected(
            talk.channel, talk.channel["id"], talk.kind, talk.key, "wf-1", talk.payload, None,
        )
    assert talk.posts == []
    assert await talk.says("yes") == "refused" and run.ran == []
    assert len(talk.posts) == 1 and '"to": "a@example.com"' in shown(talk.posts[0])
    assert await talk.says("yes") == "resumed" and run.ran == APPROVED


async def test_no_to_an_action_that_was_not_delivered_rejects_it(talk, run, fake_db):  # noqa: F811
    await talk.starts(to="a@example.com")
    fake_db.rows("pending_interrupts")[0]["interrupt_prompt"] = "mailer wants to send mail"  # from before this change
    assert await talk.says("no") == "resumed" and run.ran == REJECTED


async def test_a_lost_mark_only_shows_the_action_again(talk, run, monkeypatch):  # noqa: F811
    async def down(*args):
        raise ConnectionError("down")

    with monkeypatch.context() as patch:
        patch.setattr(pending_interrupt_dal, "set_prompt", down)
        await talk.starts(to="a@example.com")
    assert await talk.says("yes") == "refused" and len(talk.posts) == 2
    assert await talk.says("yes") == "resumed" and run.ran == APPROVED


async def test_the_answer_goes_to_the_question_it_was_given_to(talk, run, fake_db, monkeypatch):  # noqa: F811
    """The run moved on between the check and the answer: nothing is approved."""
    await talk.starts(to="a@example.com")
    real = workflow_executor.resume_workflow

    async def moved_on(workflow_id, thread_id, *args, **kwargs):
        kwargs["channel_question"] = {**kwargs["channel_question"], "id": "another"}
        return await real(workflow_id, thread_id, *args, **kwargs)

    monkeypatch.setattr(workflow_executor, "resume_workflow", moved_on)
    assert await talk.says("yes") == "refused" and run.ran == []


async def test_the_warning_comes_first(talk, run, fake_db):  # noqa: F811
    await talk.starts(to="a@example.com")
    [record] = fake_db.rows("pending_interrupts")
    question = await _question(run, record["thread_id"])
    await interrupt_notify.show_action(
        talk.channel, talk.kind, record, {**question, "may_be_partly_done": True}, talk.payload,
    )
    assert shown(talk.posts[-1]).startswith(reviewer_questions.PARTLY_DONE_WARNING)
    assert await talk.says("yes") == "resumed" and run.ran == APPROVED


async def _question(run, thread_id: str) -> dict:  # noqa: F811
    return await reviewer_questions.check_interrupt(run.compiled, {"configurable": {"thread_id": thread_id}})


async def test_a_guard_for_a_reviewer_stays_with_the_reviewer(talk, run, rows, monkeypatch):  # noqa: F811
    monkeypatch.setattr(approvals, "IN_SLACK", {"notification_channel": "approvals_page"})
    run.plan = [("send_mail", {"to": "a@example.com"})]
    await channel_liaison_flow._execute_selected(
        talk.channel, talk.channel["id"], talk.kind, talk.key, "wf-1", talk.payload, None,
    )
    assert [shown(post) for post in talk.posts] == [run_origin.WAITS_MESSAGE] and len(rows("pending")) == 1
    with pytest.raises(ReviewerRequiredError):
        await workflow_executor.resume_workflow_to_stream("r1", "wf-1", rows()[0]["thread_id"], "yes")
    assert run.ran == []


async def test_only_a_whole_action_counts_as_shown(talk, run, fake_db):  # noqa: F811
    """The warning pushed the end of it out. A yes shows it again."""
    size = 2750 if talk.kind == "slack" else 3750
    text = await talk.starts(to="a", text="x" * 100, **{"p" * (size // 2): "x" * (size // 2 - 200)})
    assert "too long" not in text
    [record] = fake_db.rows("pending_interrupts")
    record["interrupt_prompt"] = "from before"
    question = await _question(run, record["thread_id"])
    longer = {**question, "interrupt_prompt": question["interrupt_prompt"] + "y" * 3000}
    await interrupt_notify.show_action(talk.channel, talk.kind, record, longer, talk.payload)
    assert "too long" in shown(talk.posts[-1]) and record["interrupt_prompt"] == "from before"
    assert await talk.says("yes") == "refused" and run.ran == []


async def test_the_warning_counts_for_the_answer_too(talk, run, monkeypatch):  # noqa: F811
    """With it the action does not fit, so it was not shown whole."""
    describe = reviewer_questions.describe_pause
    monkeypatch.setattr(reviewer_questions, "describe_pause", lambda *a: {**describe(*a), "may_be_partly_done": True})
    monkeypatch.setattr(reviewer_questions, "PARTLY_DONE_WARNING", "w" * 3900)
    text = await talk.starts(to="a")
    assert text.endswith(TOO_LONG)
    assert await talk.says("yes") == "refused" and talk.posts[-1]["text"] == TOO_LONG and run.ran == []


NOT_SHOWN = (
    'An action waits for your answer. It could not be shown here, so it cannot be approved here. Reply "no" to reject it.'
)


async def test_an_action_that_cannot_be_delivered_is_mentioned_once(talk, run, monkeypatch):  # noqa: F811
    real = channel_replier.send_channel_message

    async def refuses_the_action(channel, kind, text, *args, **kwargs):
        return "Tool: " not in text and await real(channel, kind, text, *args, **kwargs)

    monkeypatch.setattr(channel_replier, "send_channel_message", refuses_the_action)
    run.plan = [("send_mail", {"to": "purple@example.com"})]
    await channel_liaison_flow._execute_selected(
        talk.channel, talk.channel["id"], talk.kind, talk.key, "wf-1", talk.payload, None,
    )
    assert [shown(post) for post in talk.posts] == [NOT_SHOWN]
    assert await talk.says("yes") == "refused" and run.ran == [] and len(talk.posts) == 1
    monkeypatch.setattr(channel_replier, "send_channel_message", real)
    assert await talk.says("yes") == "refused" and "purple@example.com" in shown(talk.posts[-1])
    assert await talk.says("yes") == "resumed" and run.ran == APPROVED


async def test_an_action_that_cannot_be_delivered_can_be_rejected(talk, run, monkeypatch):  # noqa: F811
    real = channel_replier.send_channel_message

    async def refuses_the_action(channel, kind, text, *args, **kwargs):
        return "Tool: " not in text and await real(channel, kind, text, *args, **kwargs)

    await talk.starts(to="first")
    monkeypatch.setattr(channel_replier, "send_channel_message", refuses_the_action)
    run.plan = [("send_mail", {"to": "second"})]
    await channel_liaison_flow._execute_selected(
        talk.channel, talk.channel["id"], talk.kind, talk.key, "wf-1", talk.payload, None,
    )
    code = shown(talk.posts[-1]).partition('Reply "no ')[2].partition('"')[0]
    assert code and await talk.says(f"no {code}") == "resumed" and run.ran == REJECTED
