"""A personal bot knows its owner by a code that only they see, and answers nobody else."""

import logging
import re
from datetime import datetime

import pytest

from app.features.channels import channel_manager, channel_replier, pairing
from app.features.workflow import routing_agent
from app.utils.encryption import encrypt_value
from tests.conftest import sign_slack, telegram_headers
from tests.features.channels.test_telegram import telegram_update

ANN = "00000000-0000-0000-0000-00000000000a"
HINT = pairing.NOT_YOURS
KINDS = ["telegram", "slack"]
OWNER = {"telegram": "42", "slack": "U9"}


@pytest.fixture
def sent(monkeypatch):
    """What the bots say: (text, payload of the message it answers)."""
    said = []

    async def send(channel, channel_type, text, payload=None, **_):
        said.append((text, payload))
        return True

    async def name(channel):
        return "TheBot"

    monkeypatch.setattr(channel_replier, "send_channel_message", send)
    monkeypatch.setattr(channel_manager, "telegram_bot_name", name)
    return said


@pytest.fixture
def bots(client, fake_db, fake_redis, as_role, sent, slack_channel, telegram_channel):
    """The two bots of Ann, not paired yet."""
    as_role("Viewer", ANN)
    fake_db.tables["trigger_channels"] = [{**slack_channel, "user_id": ANN}, {**telegram_channel, "user_id": ANN}]
    return {row["channel_type"]: row for row in fake_db.rows("trigger_channels")}


@pytest.fixture
def say(client, bots):
    """A private message, or with ``group`` one in a group."""
    counter = iter(range(1, 1000))

    async def send(kind, text, user=None, *, group=False):
        import json

        user, number = user or OWNER[kind], next(counter)
        if kind == "telegram":
            chat = {"id": -5, "type": "group"} if group else {"id": int(user), "type": "private"}
            sender = {"id": int(user), "is_bot": False, "username": "x"}
            return await client.post(
                "/webhooks/telegram/secret1", json=telegram_update(text, chat=chat, message_id=number, **{"from": sender}),
                headers=telegram_headers("secret1"),
            )
        event = {"type": "app_mention" if group else "message", "channel": "C1" if group else "D1", "ts": f"{number}.1",
                 "user": user, "text": text, **({} if group else {"channel_type": "im"})}
        body = json.dumps({"type": "event_callback", "event_id": f"E{number}", "event": event}).encode()
        return await client.post(
            "/webhooks/slack/slackkey1/events", content=body,
            headers={"Content-Type": "application/json", **sign_slack(body)},
        )

    return send


async def new_code(client, kind) -> str:
    response = await client.post(f"/user-triggers/{kind}/pairing-code")
    assert response.status_code == 200, response.text
    return response.json()["pairing_code"]


def command(kind, code) -> str:
    return f"/start {code}" if kind == "telegram" else f"connect {code}"


# -- the code -----------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
async def test_the_owner_gets_a_code_and_the_list_shows_it(client, bots, fake_db, fake_redis, kind):
    made = (await client.post(f"/user-triggers/{kind}/pairing-code")).json()
    code = made["pairing_code"]
    assert re.fullmatch(r"[A-Za-z0-9_-]{22,60}", code) and made["needs_pairing"] is True
    minutes = (datetime.fromisoformat(made["pairing_expires_at"]) - datetime.now().astimezone()).total_seconds() / 60
    assert 29 < minutes <= 30
    assert made["pairing_url"] == (f"https://t.me/TheBot?start={code}" if kind == "telegram" else None)
    [shown] = [t for t in (await client.get("/user-triggers/status")).json()["triggers"] if t["service"] == kind]
    assert {k: shown[k] for k in made} == made
    assert code not in str(fake_db.tables) and code not in str(fake_redis.redis.store)  # stored like a secret
    assert await new_code(client, kind) != code


async def test_without_the_name_of_the_bot_there_is_no_link(client, bots, monkeypatch):
    async def unknown(channel):
        return ""

    monkeypatch.setattr(channel_manager, "telegram_bot_name", unknown)
    made = (await client.post("/user-triggers/telegram/pairing-code")).json()
    assert made["pairing_code"] and made["pairing_url"] is None


@pytest.mark.parametrize("kind", KINDS)
async def test_only_the_owner_of_a_bot_sees_its_code(client, bots, as_role, kind):
    code = await new_code(client, kind)
    for role in ("Viewer", "Admin"):
        as_role(role, "00000000-0000-0000-0000-00000000000b")
        for path in ("/user-triggers/status", "/channels"):
            assert code not in (await client.get(path)).text
        assert (await client.post(f"/user-triggers/{kind}/pairing-code")).status_code == 404


async def test_connecting_gives_a_code(client, fake_db, fake_redis, as_role, sent, slack_api, monkeypatch):
    async def accepted(*args):
        return {"ok": True}

    as_role("Viewer", ANN)
    monkeypatch.setattr(channel_manager, "_telegram_call", accepted)
    slack_api.auth_test(user_id="UBOT", user="bot", team_id="T1", team="Team")
    for kind, secrets in (
        ("telegram", {"bot_token": "123:abc"}), ("slack", {"bot_token": "xoxb-1", "signing_secret": "s"}),
    ):
        body = (await client.post(f"/user-triggers/{kind}/activate", json=secrets)).json()
        assert body["needs_pairing"] is True and body["pairing_code"], kind


# -- pairing ------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
async def test_the_first_who_sends_the_code_is_the_owner(client, bots, say, sent, fake_redis, caplog, kind):
    caplog.set_level(logging.DEBUG)
    code = await new_code(client, kind)
    assert (await say(kind, command(kind, code))).status_code == 200
    assert sent[-1][0] == pairing.PAIRED and fake_redis.jobs == []
    [shown] = [t for t in (await client.get("/user-triggers/status")).json()["triggers"] if t["service"] == kind]
    assert (shown["needs_pairing"], shown["pairing_code"], shown["pairing_url"]) == (False, None, None)
    await say(kind, "run my report")
    assert [j.args[2] for j in fake_redis.jobs] == ["run my report"]
    assert code not in caplog.text


async def test_slack_takes_the_bare_code_too(client, bots, say, sent):
    await say("slack", await new_code(client, "slack"))
    assert sent[-1][0] == pairing.PAIRED


@pytest.mark.parametrize("kind", KINDS)
async def test_a_code_works_once(client, bots, say, sent, fake_redis, kind):
    code = await new_code(client, kind)
    await say(kind, command(kind, code))
    await say(kind, command(kind, code), user={"telegram": "43", "slack": "U8"}[kind])
    assert sent[-1][0] == HINT
    await say(kind, "mine", user={"telegram": "43", "slack": "U8"}[kind])
    assert fake_redis.jobs == []


@pytest.mark.parametrize("kind", KINDS)
async def test_an_old_code_does_not_work(client, bots, say, sent, fake_redis, kind):
    old = await new_code(client, kind)
    await new_code(client, kind)
    await say(kind, command(kind, old))
    assert sent[-1][0] == HINT
    fake_redis.redis.pass_time(hours=1)
    code = await new_code(client, kind)
    fake_redis.redis.pass_time(hours=0.51)
    await say(kind, command(kind, code))
    assert sent[-1][0] == HINT and fake_redis.jobs == []


@pytest.mark.parametrize("kind", KINDS)
async def test_a_code_counts_only_in_a_private_chat(client, bots, say, sent, kind):
    code = await new_code(client, kind)
    await say(kind, command(kind, code), group=True)
    assert pairing.PAIRED not in [text for text, _ in sent]
    await say(kind, command(kind, code))
    assert sent[-1][0] == pairing.PAIRED


@pytest.mark.parametrize("kind", KINDS)
async def test_wrong_codes_are_limited(client, bots, say, sent, kind):
    code = await new_code(client, kind)
    for _ in range(8):
        await say(kind, command(kind, "0" * len(code)))
    await say(kind, command(kind, code))  # the right one, after too many wrong ones
    assert pairing.PAIRED not in [text for text, _ in sent]


async def test_the_code_is_compared_in_constant_time(client, bots, say, monkeypatch):
    compared, real = [], pairing.hmac.compare_digest
    monkeypatch.setattr(pairing.hmac, "compare_digest", lambda a, b: compared.append((a, b)) or real(a, b))
    code = await new_code(client, "telegram")
    await say("telegram", f"/start {code}")
    assert compared[-1] == (code.encode(), code.encode())  # after the header of the update


# -- strangers ----------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paired", [True, False])
@pytest.mark.parametrize("group", [True, False])
async def test_a_stranger_gets_one_sentence_and_starts_nothing(client, bots, say, sent, fake_redis, kind, paired, group):
    if paired:
        await say(kind, command(kind, await new_code(client, kind)))
    sent.clear()
    stranger = {"telegram": "43", "slack": "U8"}[kind]
    for text in ("run the report", "yes", "/start"):
        await say(kind, text, user=stranger, group=group)
    assert [text for text, _ in sent] == [HINT] and fake_redis.jobs == []
    assert len(HINT) < 160


@pytest.mark.parametrize("kind", KINDS)
async def test_a_queued_message_of_a_stranger_starts_nothing(bots, fake_db, monkeypatch, kind):
    """Queued before the bot had an owner, or before it got another one."""
    async def fail(*args, **kwargs):
        raise AssertionError("went on")

    monkeypatch.setattr(routing_agent, "_answer_what_waits", fail)
    payload = {
        "telegram": {"chat_id": "43", "chat_type": "private", "from_id": "43", "text": "yes"},
        "slack": {"slack_channel": "D1", "thread_ts": "1.1", "ts": "1.1", "slack_user_id": "U8", "is_dm": True},
    }[kind]
    result = await routing_agent.route_incoming_message(bots[kind]["id"], kind, "yes", {}, payload)
    assert result["status"] == "ignored" and fake_db.rows("routing_logs") == []


async def test_another_bot_does_not_know_the_owner_of_the_last_one(client, fake_db, bots, say, slack_api, monkeypatch):
    async def accepted(*args):
        return {"ok": True}

    monkeypatch.setattr(channel_manager, "_telegram_call", accepted)
    for kind in KINDS:
        await say(kind, command(kind, await new_code(client, kind)))
    slack_api.auth_test(user_id="UBOT", user="bot", team_id="T1", team="Team")
    same = await client.post("/user-triggers/telegram/activate", json={"bot_token": "123:new"})
    assert same.json()["needs_pairing"] is False
    same = await client.post("/user-triggers/slack/activate", json={"bot_token": "xoxb-2", "signing_secret": "s"})
    assert same.json()["needs_pairing"] is False
    slack_api.auth_test(user_id="UOTHER", user="bot", team_id="T2", team="Team")
    other = await client.post("/user-triggers/telegram/activate", json={"bot_token": "999:abc"})
    assert other.json()["needs_pairing"] is True
    other = await client.post("/user-triggers/slack/activate", json={"bot_token": "xoxb-3", "signing_secret": "s"})
    assert other.json()["needs_pairing"] is True


async def test_shared_bots_answer_everybody(client, fake_db, fake_redis, telegram_channel, sent):
    for user in (1, 2):
        chat, sender = {"id": user, "type": "private"}, {"id": user, "is_bot": False}
        await client.post(
            "/webhooks/telegram/secret1", json=telegram_update("hello", chat=chat, **{"from": sender}),
            headers=telegram_headers("secret1"),
        )
    assert len(fake_redis.jobs) == 2 and sent == []


async def test_nobody_can_name_the_sender_of_a_bot_in_a_request(client, bots, fake_db, monkeypatch):
    from app.features.channels.channel_secrets import merge_config

    assert merge_config("telegram", {}, {pairing.SENDER_FIELD: "43"}) == {}


async def test_a_bot_with_an_unreadable_code_stays_closed(client, bots, say, sent, fake_redis):
    code = await new_code(client, "telegram")
    [key] = [k for k in fake_redis.redis.store if k.startswith(pairing.CODE_PREFIX)]
    fake_redis.redis.store[key] = "no date|" + encrypt_value("x")[:-4]
    await say("telegram", f"/start {code}")
    assert sent[-1][0] == HINT
    assert (await client.get("/user-triggers/status")).status_code == 200
