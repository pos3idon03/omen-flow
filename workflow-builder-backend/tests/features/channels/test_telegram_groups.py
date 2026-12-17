"""In a Telegram group only the person who asked can answer. The updates have the shapes that Telegram sends."""

import asyncio
import functools
import json
from types import SimpleNamespace

import httpx
import pytest

from app.features.channels import channel_manager, channel_replier
from app.features.channels.channel_replier import extract_sender_key
from app.features.queue import rate_limiter, worker
from app.features.workflow import channel_liaison_flow, routing_agent
from tests.features.approvals import conftest as approvals
from tests.features.approvals.conftest import rows, run, work  # noqa: F401
from tests.features.channels.test_one_yes_for_one_action import waiting
from tests.features.channels.test_slack_events import pending_row
from tests.features.channels.test_the_sender_sees_the_action import APPROVED, REJECTED
from tests.conftest import telegram_headers, telegram_update_ids

AS_YOURSELF = "Please write as yourself, not as a channel or anonymous admin."
ALICE = {"id": 42, "is_bot": False, "first_name": "Alice", "username": "alice", "language_code": "en"}
BOB = {"id": 43, "is_bot": False, "first_name": "Bob"}  # not everybody has a username
PRIVATE = {"id": 42, "first_name": "Alice", "username": "alice", "type": "private"}
GROUP = {"id": -4001, "title": "Team", "type": "group", "all_members_are_administrators": True}
SUPERGROUP = {"id": -1001234567890, "title": "Team", "username": "team", "type": "supergroup"}
GROUPS = pytest.mark.parametrize("chat", [GROUP, SUPERGROUP], ids=["group", "supergroup"])

NEWS = {"id": -1009876543210, "title": "News", "username": "news", "type": "channel"}
NOT_A_PERSON = {
    "anonymous admin": {
        "from": {"id": 1087968824, "is_bot": True, "first_name": "Group", "username": "GroupAnonymousBot"},
        "sender_chat": SUPERGROUP, "author_signature": "Boss",
    },
    "as a channel": {
        "from": {"id": 136817688, "is_bot": True, "first_name": "Channel", "username": "Channel_Bot"}, "sender_chat": NEWS,
    },
    "nobody": {"from": None},
}
# Telegram puts each post of a linked channel into its group.
LINKED_POST = {
    "from": {"id": 777000, "is_bot": False, "first_name": "Telegram"}, "sender_chat": NEWS, "is_automatic_forward": True,
    "forward_from_chat": NEWS, "forward_from_message_id": 5, "forward_date": 1797100000,
}


def update(chat: dict, sender: dict | None, text: str | None, **more) -> dict:
    message = {"message_id": 7, "from": sender, "chat": chat, "date": 1797100000, **more}
    if sender is None:
        del message["from"]
    if text is not None:
        message["text"] = text
    names = [word.strip(",.!:") for word in (text or "").split() if word.startswith("@")]
    if names:
        message["entities"] = [{"type": "mention", "offset": text.index(n), "length": len(n)} for n in names]
    return {"update_id": next(telegram_update_ids), "message": message}


@pytest.fixture
def telegram(client, telegram_channel, fake_redis, monkeypatch):
    """``await telegram(update)`` delivers it and runs its job. ``posts`` are the messages of the bot."""
    posts, calls, state = [], [], {"getMe": True}

    async def answer(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[1]
        calls.append(method)
        if method == "getMe":
            if state["getMe"] == "slow":
                await asyncio.sleep(1)
            return httpx.Response(200, json={"ok": state["getMe"], "result": {"id": 123, "is_bot": True, "username": "TheBot"}})
        posts.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    stub = SimpleNamespace(
        AsyncClient=functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(answer)),
        Timeout=httpx.Timeout, HTTPError=httpx.HTTPError, InvalidURL=httpx.InvalidURL,
    )
    monkeypatch.setattr(channel_replier, "httpx", stub)
    monkeypatch.setattr(channel_manager, "httpx", stub)
    monkeypatch.setattr(channel_manager, "_telegram_names", {}, raising=False)

    async def deliver(body: dict) -> str:
        before = len(fake_redis.jobs)
        response = await client.post("/webhooks/telegram/secret1", json=body, headers=telegram_headers("secret1"))
        assert response.status_code == 200
        if len(fake_redis.jobs) == before:
            return response.json()["status"]
        job = fake_redis.jobs[-1]
        return (await worker.run_routed_trigger({"job_try": 1}, *job.args, **job.kwargs))["status"]

    deliver.posts, deliver.calls, deliver.state, deliver.channel = posts, calls, state, telegram_channel
    return deliver


@pytest.fixture
def asks(telegram, run, fake_db, monkeypatch):  # noqa: F811
    """Alice, or somebody else, starts the workflow in a chat, through its suggestion. It asks them about an action."""
    monkeypatch.setattr(approvals, "IN_SLACK", {"notification_channel": "chat"})

    async def ask(chat: dict, sender: dict = ALICE, to: str = "first") -> dict:
        run.plan = [("send_mail", {"to": to})]
        key = str(chat["id"]) if chat["type"] == "private" else f"{chat['id']}:{sender['id']}"
        row = pending_row(telegram.channel["id"], key)
        payload = {"chat_id": str(chat["id"]), "chat_type": chat["type"], "from_id": str(sender["id"]), "message_id": "6"}
        fake_db.seed("pending_route_selections", row | {"channel_type": "telegram", "payload": {
            "primary": {"id": "wf-1", "name": "Mailer"}, "alternatives": [], "event_payload": payload,
        }})
        assert await telegram(update(chat, sender, "yes")) == "routed"
        assert f'"to": "{to}"' in telegram.posts[-1]["text"] and telegram.posts[-1]["chat_id"] == str(chat["id"])
        return telegram.posts[-1]

    return ask


@pytest.fixture
def new_requests(monkeypatch):
    """What was taken for a new request, and from whom."""
    class Seen(list):
        payloads: list[dict] = []

    seen = Seen()
    seen.payloads = []

    async def propose(**kwargs):
        seen.payloads.append(kwargs["event_payload"])
        seen.append((kwargs["sender_key"], kwargs["message"]))
        return {"status": "pending_confirmation"}

    async def one(channel_type, allowed):  # else the General Assistant answers
        return [{"id": "wf-1", "name": "A", "description": ""}]

    monkeypatch.setattr(routing_agent, "propose_route_and_persist", propose)
    monkeypatch.setattr(channel_liaison_flow, "fetch_candidate_workflows", one)
    return seen


@pytest.fixture(autouse=True)
def has_a_model(telegram_channel, fake_db):
    for row in fake_db.rows("trigger_channels"):
        row["llm_config_id"] = "llm-1"


# -- who is who --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("chat,key", [(PRIVATE, "42"), (GROUP, "-4001:42"), (SUPERGROUP, "-1001234567890:42")])
async def test_the_key_of_a_sender(telegram, fake_redis, new_requests, chat, key):
    await telegram(update(chat, ALICE, "write a memo"))
    assert new_requests == [(key, "write a memo")]
    payload = fake_redis.jobs[0].args[4]
    assert (payload["chat_id"], payload["chat_type"], payload["from_id"]) == (str(chat["id"]), chat["type"], "42")


@pytest.mark.parametrize("payload", [
    {}, {"chat_id": "-4001"}, {"chat_id": "1001"}, {"chat_id": "-4001", "chat_type": "group"},
    {"chat_id": "-4001", "chat_type": "supergroup", "from_id": ""}, {"chat_type": "group", "from_id": "42"},
    {"chat_id": "-100", "chat_type": "channel", "from_id": "42"}, {"chat_type": "private", "from_id": "42"},
    {"chat_id": "-4001", "chat_type": "group", "from": "alice"},
])
async def test_without_a_sender_nothing_runs(telegram, run, new_requests, payload):  # noqa: F811
    """A workflow would start without a confirmation."""
    assert extract_sender_key("telegram", payload) == ""
    out = await routing_agent.route_incoming_message(telegram.channel["id"], "telegram", "yes", {}, payload)
    assert out["status"] == "no_sender" and new_requests == []


# -- only the one who asked ----------------------------------------------------------------------------------------------------------

@GROUPS
@pytest.mark.parametrize("text", ["yes", "no", "approved", "something else"])
async def test_another_member_answers_nothing(telegram, asks, run, new_requests, chat, text):  # noqa: F811
    await asks(chat)
    for sender in (BOB, {**BOB, "username": "alice"}):  # a name can be changed
        assert await telegram(update(chat, sender, text)) == "pending_confirmation"
    assert run.ran == [] and await waiting(run) == {"first"}
    assert new_requests == [(f"{chat['id']}:43", text)] * 2, "it is a request of their own"
    assert await telegram(update(chat, ALICE, "yes")) == "resumed" and run.ran == APPROVED


@pytest.mark.parametrize("chat", [PRIVATE, GROUP, SUPERGROUP])
async def test_the_one_who_asked_can_reject_too(telegram, asks, run, chat):  # noqa: F811
    await asks(chat)
    assert await telegram(update(chat, ALICE, "no")) == "resumed" and run.ran == REJECTED
    assert {post["chat_id"] for post in telegram.posts} == {str(chat["id"])}


@GROUPS
async def test_two_members_do_not_need_codes(telegram, asks, run, chat):  # noqa: F811
    await asks(chat)
    post = await asks(chat, BOB, to="second")
    assert post["text"].endswith('Reply "yes" to approve. Any other answer rejects it.')
    assert await telegram(update(chat, BOB, "yes")) == "resumed"
    assert run.ran == APPROVED and await waiting(run) == {"first"}


async def test_the_same_person_in_another_chat_answers_nothing(telegram, asks, run, new_requests):  # noqa: F811
    await asks(GROUP)
    await telegram(update(PRIVATE, ALICE, "yes"))
    await telegram(update(SUPERGROUP, ALICE, "yes"))
    assert run.ran == [] and [key for key, _ in new_requests] == ["42", "-1001234567890:42"]


# -- not a person ---------------------------------------------------------------------------------------------------------------------

@GROUPS
@pytest.mark.parametrize("who", NOT_A_PERSON)
async def test_who_does_not_write_as_themselves_starts_and_answers_nothing(
    telegram, asks, run, fake_redis, new_requests, chat, who,  # noqa: F811
):
    await asks(chat)
    jobs, more = len(fake_redis.jobs), dict(NOT_A_PERSON[who])
    sender = more.pop("from")
    if who == "anonymous admin":
        more["sender_chat"] = chat
    for text in ("yes", "write a memo"):
        assert await telegram(update(chat, sender, text, **more)) == "ignored"
        assert telegram.posts[-1] == {"chat_id": str(chat["id"]), "text": AS_YOURSELF, "reply_to_message_id": 7}
    assert len(fake_redis.jobs) == jobs and new_requests == [] and await waiting(run) == {"first"}


@GROUPS
async def test_a_post_of_a_linked_channel_is_ignored_without_a_reply(telegram, asks, run, fake_redis, chat):  # noqa: F811
    await asks(chat)
    jobs, posts, more = len(fake_redis.jobs), len(telegram.posts), dict(LINKED_POST)
    assert await telegram(update(chat, more.pop("from"), "yes", **more)) == "ignored"
    assert len(fake_redis.jobs) == jobs and len(telegram.posts) == posts and await waiting(run) == {"first"}


async def test_a_file_of_an_anonymous_admin_is_not_even_fetched(telegram, fake_db):
    more = dict(NOT_A_PERSON["anonymous admin"])
    body = update(SUPERGROUP, more.pop("from"), None, photo=[{"file_id": "big"}], **more)
    assert await telegram(body) == "ignored"
    assert telegram.calls == ["sendMessage"] and fake_db.rows("pending_route_selections") == []


async def test_these_replies_fall_under_the_rate_limit(telegram, monkeypatch, fake_redis):
    monkeypatch.setattr(rate_limiter, "_RATE_LIMIT_PER_SENDER", 2)
    more = dict(NOT_A_PERSON["as a channel"])
    sender = more.pop("from")
    assert [await telegram(update(SUPERGROUP, sender, "News!", **more)) for _ in range(5)] == ["ignored"] * 2 + ["rate_limited"] * 3
    assert [post["text"] for post in telegram.posts][:2] == [AS_YOURSELF] * 2 and len(telegram.posts) == 3
    assert await telegram(update(SUPERGROUP, ALICE, "hi")) == "rate_limited", "the limit is that of the chat"


@pytest.mark.parametrize("what", [
    {"new_chat_members": [BOB]}, {"new_chat_title": "Team 2", "sender_chat": SUPERGROUP}, {"pinned_message": {"message_id": 1}},
])
async def test_a_message_without_words_is_no_answer_in_a_group(telegram, asks, run, what):  # noqa: F811
    """Telegram also sends one when somebody joins, or changes the group."""
    await asks(SUPERGROUP)
    before = len(telegram.posts)
    assert await telegram(update(SUPERGROUP, ALICE, None, **what)) == "ignored"
    assert run.ran == [] and await waiting(run) == {"first"} and len(telegram.posts) == before


async def test_another_bot_is_ignored_without_a_reply(telegram):
    assert await telegram(update(GROUP, {"id": 9, "is_bot": True, "username": "otherbot"}, "yes")) == "ignored"
    assert telegram.posts == []


# -- the bot's own name -----------------------------------------------------------------------------------------------------------------

@GROUPS
@pytest.mark.parametrize("text", ["@TheBot yes", "yes @thebot", "@thebot, yes!", "Yes, @thebot", "yes @TheBot!"])
async def test_a_yes_with_the_name_of_the_bot_approves(telegram, asks, run, chat, text):  # noqa: F811
    await asks(chat)
    assert await telegram(update(chat, ALICE, text)) == "resumed" and run.ran == APPROVED


@pytest.mark.parametrize("text", ["@otherbot yes", "yes @thebot2", "yes @bob"])
async def test_the_name_of_somebody_else_stays(telegram, asks, run, text):  # noqa: F811
    await asks(GROUP)
    assert await telegram(update(GROUP, ALICE, text)) == "resumed" and run.ran == REJECTED


async def test_a_request_is_passed_on_without_the_name(telegram, new_requests):
    await telegram(update(GROUP, ALICE, "@thebot write to ann@thebot.example and @thebot2"))
    assert new_requests == [("-4001:42", "write to ann@thebot.example and @thebot2")]
    [payload] = new_requests.payloads
    assert payload["text"] == "write to ann@thebot.example and @thebot2" and "has_mention" not in payload


async def test_only_the_name_of_the_bot_is_no_answer(telegram, asks, run):  # noqa: F811
    await asks(GROUP)
    assert await telegram(update(GROUP, ALICE, "@TheBot")) == "ignored" and await waiting(run) == {"first"}


async def test_telegram_is_asked_for_the_name_once_and_only_when_it_is_needed(telegram, new_requests):
    await telegram(update(GROUP, ALICE, "hello"))
    await telegram(update(PRIVATE, ALICE, "@thebot hello"))
    assert "getMe" not in telegram.calls
    for _ in range(2):
        await telegram(update(GROUP, ALICE, "@thebot hello"))
    assert telegram.calls.count("getMe") == 1


async def test_without_the_name_the_text_stays_and_it_is_asked_for_again(telegram, new_requests, caplog):
    telegram.state["getMe"] = False
    await telegram(update(GROUP, ALICE, "@thebot hello"))
    telegram.state["getMe"] = True
    await telegram(update(GROUP, ALICE, "@thebot hello"))
    assert [text for _, text in new_requests] == ["@thebot hello", "hello"] and "123:abc" not in caplog.text


@GROUPS
@pytest.mark.parametrize("text", ["yes @thebot", "@thebot no", "@thebot yes!", "ok @thebot"])
@pytest.mark.parametrize("why", [False, "slow"])
async def test_a_short_answer_is_asked_again_while_the_name_is_unknown(
    telegram, asks, run, monkeypatch, chat, text, why,  # noqa: F811
):
    monkeypatch.setattr(channel_manager, "_NAME_TIMEOUT", 0.01, raising=False)
    question = await asks(chat)
    telegram.state["getMe"] = why
    before = len(telegram.posts)
    assert await telegram(update(chat, ALICE, text)) == "asked_again"
    assert run.ran == [] and await waiting(run) == {"first"}
    assert [post["text"] for post in telegram.posts[before:]] == [question["text"]]
    assert await telegram(update(chat, ALICE, "yes")) == "resumed" and run.ran == APPROVED


async def test_two_open_questions_are_both_asked_again_with_their_codes(telegram, asks, run):  # noqa: F811
    await asks(GROUP)
    run.plan = [("send_mail", {"to": "second"})]
    payload = {"chat_id": "-4001", "chat_type": "group", "from_id": "42", "message_id": "6"}
    await channel_liaison_flow._execute_selected(
        telegram.channel, telegram.channel["id"], "telegram", "-4001:42", "wf-1", payload, None,
    )
    telegram.state["getMe"] = False
    before = len(telegram.posts)
    assert await telegram(update(GROUP, ALICE, "no @thebot")) == "asked_again" and run.ran == []
    assert ['Reply "yes ' in post["text"] for post in telegram.posts[before:]] == [True, True]


async def test_a_longer_answer_is_one_without_the_name_too(telegram, asks, run):  # noqa: F811
    await asks(GROUP)
    telegram.state["getMe"] = False
    assert await telegram(update(GROUP, ALICE, "@thebot please use the other address")) == "resumed" and run.ran == REJECTED


async def test_the_webhook_never_waits_for_the_name(client, telegram, fake_redis):
    telegram.state["getMe"] = "slow"
    response = await client.post("/webhooks/telegram/secret1", json=update(GROUP, ALICE, "yes @thebot"), headers=telegram_headers("secret1"))
    assert response.json()["status"] == "accepted" and len(fake_redis.jobs) == 1 and telegram.calls == []
