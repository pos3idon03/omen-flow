"""Channel secrets are encrypted at rest and never returned or logged."""

import logging

import httpx
import pytest

from app.features.channels import attachment_fetcher, channel_manager, channel_replier
from app.features.channels.channel_replier import send_channel_message
from app.features.channels.channel_secrets import (
    SECRET_FIELDS,
    get_secret,
    merge_config,
    redact_config,
    scrub,
)
from app.utils.encryption import decrypt_value, encrypt_value

TOKEN = "123:SECRET"


async def make_channel(client, **config) -> str:
    r = await client.post(
        "/channels", json={"channel_type": "telegram", "name": "t", "config": config},
    )
    assert r.status_code == 201
    return r.json()["id"]


def row(fake_db) -> dict:
    return fake_db.tables["trigger_channels"][0]


# -- unit: the four helpers ----------------------------------------------------

def test_secret_fields_table():
    assert SECRET_FIELDS == {
        "telegram": ("bot_token",),
        "slack": ("bot_token", "signing_secret"),
    }


def test_merge_encrypts_incoming_and_keeps_server_keys():
    merged = merge_config(
        "telegram",
        {"bot_token": encrypt_value("old"), "bot_name": "srv", "label": "a"},
        {"bot_token": TOKEN, "label": "b", "bot_token_set": False},
    )
    assert decrypt_value(merged["bot_token"]) == TOKEN
    assert merged["bot_name"] == "srv"
    assert merged["label"] == "b"
    assert "bot_token_set" not in merged


@pytest.mark.parametrize("incoming", [{}, {"bot_token": ""}, {"bot_token": "  "}, {"bot_token_set": True}])
def test_merge_keeps_stored_secret_when_incoming_is_missing_or_blank(incoming):
    stored = {"bot_token": encrypt_value(TOKEN)}
    assert merge_config("telegram", stored, incoming) == stored


def test_merge_never_double_encrypts_a_stored_value():
    stored = {"bot_token": encrypt_value(TOKEN)}
    assert merge_config("telegram", stored, {"bot_token": stored["bot_token"]}) == stored


def test_merge_handles_every_slack_secret():
    merged = merge_config("slack", {}, {"bot_token": "xoxb-1", "signing_secret": "sig"})
    assert decrypt_value(merged["bot_token"]) == "xoxb-1"
    assert decrypt_value(merged["signing_secret"]) == "sig"


def test_unknown_channel_type_still_encrypts_known_secret_names():
    merged = merge_config("whatsapp", {}, {"bot_token": TOKEN})
    assert merged["bot_token"] != TOKEN


def test_redact_replaces_secrets_with_flags():
    stored = merge_config("slack", {}, {"bot_token": "xoxb-1", "team_name": "T"})
    assert redact_config("slack", stored) == {
        "team_name": "T", "bot_token_set": True, "signing_secret_set": False,
    }


def test_get_secret_roundtrip_and_empty():
    ch = {"id": "c", "config": {"bot_token": encrypt_value(TOKEN)}}
    assert get_secret(ch, "bot_token") == TOKEN
    assert get_secret(ch, "signing_secret") == ""
    assert get_secret({"id": "c"}, "bot_token") == ""


def test_get_secret_returns_empty_and_logs_no_value_when_undecryptable(caplog):
    ch = {"id": "chan-9", "config": {"bot_token": "not-a-fernet-token-SECRET"}}
    with caplog.at_level(logging.WARNING):
        assert get_secret(ch, "bot_token") == ""
    assert "chan-9" in caplog.text and "bot_token" in caplog.text
    assert "SECRET" not in caplog.text


def test_scrub():
    assert scrub("POST /bot123:SECRET/x", "123:SECRET", "") == "POST /bot***/x"
    assert scrub("nothing", "123:SECRET") == "nothing"


# -- API ------------------------------------------------------------------------

async def test_token_is_encrypted_and_never_returned(client, fake_db):
    r = await client.post(
        "/channels",
        json={"channel_type": "telegram", "name": "t", "config": {"bot_token": TOKEN}},
    )
    assert "SECRET" not in r.text
    assert r.json()["config"] == {"bot_token_set": True}
    assert "SECRET" not in str(fake_db.tables["trigger_channels"])
    assert get_secret(row(fake_db), "bot_token") == TOKEN


async def test_reads_and_activate_never_return_the_token(client, fake_db, monkeypatch):
    cid = await make_channel(client, bot_token=TOKEN)
    listing = await client.get("/channels")
    single = await client.get(f"/channels/{cid}")
    assert "SECRET" not in listing.text + single.text
    assert single.json()["config"] == {"bot_token_set": True}
    assert listing.json()[0]["config"] == {"bot_token_set": True}

    async def fake_register(channel_id, bot_token):
        assert bot_token == TOKEN
        return "evt", "evt"

    monkeypatch.setattr(channel_manager, "_register_telegram_webhook", fake_register)
    act = await client.post(f"/channels/{cid}/activate")
    assert act.status_code == 200
    assert "SECRET" not in act.text


async def test_rename_keeps_the_token(client, fake_db):
    cid = await make_channel(client, bot_token=TOKEN)
    r = await client.put(
        f"/channels/{cid}", json={"name": "new", "config": {"bot_token_set": True}},
    )
    assert r.status_code == 200
    assert r.json()["name"] == "new"
    assert r.json()["config"] == {"bot_token_set": True}
    assert get_secret(row(fake_db), "bot_token") == TOKEN
    assert "bot_token_set" not in row(fake_db)["config"]


async def test_replacing_the_token_encrypts_the_new_one(client, fake_db):
    cid = await make_channel(client, bot_token=TOKEN)
    await client.put(f"/channels/{cid}", json={"config": {"bot_token": "9:NEW"}})
    assert get_secret(row(fake_db), "bot_token") == "9:NEW"
    assert "NEW" not in str(row(fake_db)["config"])


async def test_client_edit_keeps_server_written_keys(client, fake_db):
    cid = await make_channel(client, bot_token=TOKEN)
    row(fake_db)["config"]["bot_name"] = "srv"
    await client.put(f"/channels/{cid}", json={"config": {"bot_token_set": True}})
    assert row(fake_db)["config"]["bot_name"] == "srv"


async def test_set_flags_sent_by_a_client_are_not_stored(client, fake_db):
    await make_channel(client, bot_token=TOKEN, bot_token_set=False)
    assert "_set" not in str(row(fake_db)["config"])


async def test_client_cannot_set_user_id_event_key_or_is_active(client, fake_db):
    forged = {"user_id": "u-evil", "event_key": "guess", "is_active": True}
    r = await client.post(
        "/channels",
        json={
            "channel_type": "telegram", "name": "t",
            "config": {"bot_token": TOKEN, **forged}, **forged,
        },
    )
    assert r.status_code == 201
    assert r.json()["is_shared"] is True
    assert r.json()["is_active"] is False
    stored = row(fake_db)
    assert stored.get("user_id") is None
    assert stored.get("event_key") is None
    assert stored["is_active"] is False

    cid = r.json()["id"]
    await client.put(f"/channels/{cid}", json={"name": "x", "config": forged, **forged})
    stored = row(fake_db)
    assert stored.get("user_id") is None
    assert stored.get("event_key") is None
    assert stored["is_active"] is False


async def test_is_shared_follows_user_id(client, fake_db):
    cid = await make_channel(client, bot_token=TOKEN)
    assert (await client.get(f"/channels/{cid}")).json()["is_shared"] is True
    row(fake_db)["user_id"] = "u-1"
    assert (await client.get(f"/channels/{cid}")).json()["is_shared"] is False


async def test_user_trigger_activation_stores_the_token_encrypted(client, fake_db, monkeypatch):
    async def fake_register(channel_id, bot_token):
        return "evt", "evt"

    monkeypatch.setattr(channel_manager, "_register_telegram_webhook", fake_register)
    r = await client.post("/user-triggers/telegram/activate", json={"bot_token": TOKEN})
    assert r.status_code == 200, r.text
    assert "SECRET" not in r.text
    assert "SECRET" not in str(fake_db.tables["trigger_channels"])
    assert get_secret(row(fake_db), "bot_token") == TOKEN


# -- no leaks through errors and logs -------------------------------------------

def _raising(exc: Exception):
    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *e):
            return None

        async def post(self, *a, **k):
            raise exc

        async def get(self, *a, **k):
            raise exc

    class _Stub:
        AsyncClient = _Client
        Timeout = httpx.Timeout
        HTTPError = httpx.HTTPError

    return _Stub


def _url_error() -> httpx.ConnectError:
    return httpx.ConnectError(f"cannot reach https://api.telegram.org/bot{TOKEN}/x")


async def test_failed_send_does_not_log_the_token(caplog, telegram_channel, monkeypatch):
    monkeypatch.setattr(channel_replier, "httpx", _raising(_url_error()))
    with caplog.at_level(logging.DEBUG):
        assert await send_channel_message(telegram_channel, "telegram", "1", "hi") is False
    assert "SECRET" not in caplog.text
    assert "ConnectError" in caplog.text


async def test_failed_activation_leaks_nothing(client, fake_db, monkeypatch, caplog):
    cid = await make_channel(client, bot_token=TOKEN)
    monkeypatch.setattr(channel_manager, "httpx", _raising(_url_error()))
    with caplog.at_level(logging.DEBUG):
        r = await client.post(f"/channels/{cid}/activate")
    assert r.status_code >= 400
    assert "SECRET" not in r.text + caplog.text


async def test_failed_deactivation_leaks_nothing(client, fake_db, monkeypatch, caplog):
    cid = await make_channel(client, bot_token=TOKEN)
    row(fake_db)["is_active"] = True
    monkeypatch.setattr(channel_manager, "httpx", _raising(_url_error()))
    with caplog.at_level(logging.DEBUG):
        r = await client.post(f"/channels/{cid}/deactivate")
    assert r.status_code == 200
    assert "SECRET" not in r.text + caplog.text


async def test_failed_attachment_download_does_not_log_the_token(monkeypatch, caplog):
    monkeypatch.setattr(attachment_fetcher, "httpx", _raising(_url_error()))
    msg = {"photo": [{"file_id": "f"}]}
    with caplog.at_level(logging.DEBUG):
        assert await attachment_fetcher.fetch_telegram_attachments(TOKEN, msg) == []
    assert "SECRET" not in caplog.text
