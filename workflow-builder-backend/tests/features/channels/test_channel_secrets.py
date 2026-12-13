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
from app.utils.errors import WorkflowBuilderError
from app.utils.encryption import decrypt_value, encrypt_value
from tests.conftest import telegram_headers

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


def test_merge_always_encrypts_an_incoming_secret():
    merged = merge_config("telegram", {"bot_token": TOKEN}, {"bot_token": TOKEN})
    assert merged["bot_token"] != TOKEN
    assert decrypt_value(merged["bot_token"]) == TOKEN


def test_merge_drops_secrets_the_type_does_not_use():
    merged = merge_config(
        "telegram", {"signing_secret": "old"}, {"signing_secret": "sig", "bot_token": TOKEN},
    )
    assert "signing_secret" not in merged
    assert redact_config("telegram", {"signing_secret": "x", "bot_token": "y"}) == {
        "bot_token_set": True,
    }


def test_merge_ignores_server_fields_from_clients_but_accepts_server_values():
    stored = {"bot_name": "srv"}
    merged = merge_config("telegram", stored, {"bot_name": "evil", "team_id": "t"})
    assert merged == {"bot_name": "srv"}
    merged = merge_config("telegram", stored, {}, server_values={"bot_name": "new"})
    assert merged == {"bot_name": "new"}


def test_null_secret_keeps_the_stored_one():
    stored = {"bot_token": encrypt_value(TOKEN)}
    assert merge_config("telegram", stored, {"bot_token": None}) == stored


@pytest.mark.parametrize("bad", [12345, {"a": "SECRETVAL"}, ["SECRETVAL"], True])
def test_non_string_secret_is_a_400_that_does_not_echo_it(bad):
    with pytest.raises(WorkflowBuilderError) as info:
        merge_config("telegram", {}, {"bot_token": bad})
    assert info.value.status_code == 400
    assert "bot_token" in info.value.message and "SECRETVAL" not in info.value.message


def test_merge_handles_every_slack_secret():
    merged = merge_config("slack", {}, {"bot_token": "xoxb-1", "signing_secret": "sig"})
    assert decrypt_value(merged["bot_token"]) == "xoxb-1"
    assert decrypt_value(merged["signing_secret"]) == "sig"


def test_unknown_channel_type_still_encrypts_known_secret_names():
    merged = merge_config("whatsapp", {}, {"bot_token": TOKEN})
    assert merged["bot_token"] != TOKEN


def test_redact_replaces_secrets_with_flags():
    stored = merge_config("slack", {}, {"bot_token": "xoxb-1", "label": "T"})
    assert redact_config("slack", stored) == {
        "label": "T", "bot_token_set": True, "signing_secret_set": False,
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

    async def fake_register(channel_id, bot_token, **_):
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
    # A personal bot is not served by /channels at all.
    assert (await client.get(f"/channels/{cid}")).status_code == 404
    assert (await client.get("/channels")).json() == []


async def test_user_trigger_activation_stores_the_token_encrypted(client, fake_db, monkeypatch):
    async def fake_register(channel_id, bot_token, **_):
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
        assert await send_channel_message(telegram_channel, "telegram", "hi", {"chat_id": "1"}) is False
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
        assert await attachment_fetcher.fetch_telegram_attachments(TOKEN, msg, folder="channels/c") == []
    assert "SECRET" not in caplog.text


async def test_failed_attachment_status_error_does_not_log_the_token(monkeypatch, caplog):
    url = f"https://api.telegram.org/bot{TOKEN}/getFile"

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *e):
            return None

        async def get(self, *a, **k):
            return httpx.Response(404, request=httpx.Request("GET", url))

    class _Stub:
        AsyncClient = _Client
        Timeout = httpx.Timeout

    monkeypatch.setattr(attachment_fetcher, "httpx", _Stub)
    with caplog.at_level(logging.DEBUG):
        out = await attachment_fetcher.fetch_telegram_attachments(
            TOKEN, {"photo": [{"file_id": "f"}]}, folder="channels/c",
        )
    assert out == []
    assert "SECRET" not in caplog.text
    assert "HTTPStatusError" in caplog.text


async def test_send_failure_description_is_scrubbed(caplog, telegram_channel, monkeypatch):
    from tests.features.channels.test_telegram import FakeTelegramAPI

    api = FakeTelegramAPI()
    api.post_body = {"ok": False, "description": "bad token 123:abc"}
    monkeypatch.setattr(channel_replier, "httpx", api.client_factory())
    with caplog.at_level(logging.DEBUG):
        assert await send_channel_message(telegram_channel, "telegram", "hi", {"chat_id": "1"}) is False
    assert "123:abc" not in caplog.text


# -- 422 bodies, event_key and path logging ---------------------------------------

async def test_422_does_not_echo_the_token_on_channels(client, fake_db):
    r = await client.post(
        "/channels", json={"channel_type": "telegram", "config": {"bot_token": TOKEN}},
    )
    assert r.status_code == 422
    assert "SECRET" not in r.text
    assert set(r.json()["detail"][0]) == {"type", "loc", "msg"}


async def test_422_does_not_echo_a_non_string_token_on_user_triggers(client, fake_db):
    r = await client.post(
        "/user-triggers/telegram/activate", json={"bot_token": {"x": "SECRETVAL"}},
    )
    assert r.status_code == 422
    assert "SECRETVAL" not in r.text


async def test_non_string_token_on_create_is_a_400(client, fake_db):
    r = await client.post(
        "/channels",
        json={"channel_type": "telegram", "name": "t", "config": {"bot_token": 123}},
    )
    assert r.status_code == 400
    assert "bot_token" in r.json()["detail"]


async def test_event_key_is_not_returned(client, fake_db):
    cid = await make_channel(client, bot_token=TOKEN)
    row(fake_db)["event_key"] = "webhooksecret99"
    assert "webhooksecret99" not in (await client.get("/channels")).text
    assert "webhooksecret99" not in (await client.get(f"/channels/{cid}")).text


async def test_webhook_path_secret_is_masked_in_logs(client, telegram_channel, fake_redis, caplog):
    with caplog.at_level(logging.DEBUG):
        await client.post("/webhooks/telegram/secret1", json={"update_id": 1}, headers=telegram_headers("secret1"))
    assert "secret1" not in caplog.text
    assert "/webhooks/telegram/***" in caplog.text


def test_uvicorn_access_log_is_masked():
    from app.utils.log_masking import MaskWebhookPathFilter

    rec = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "POST", "/webhooks/telegram/secret1", "1.1", 200), None,
    )
    MaskWebhookPathFilter().filter(rec)
    assert "secret1" not in rec.getMessage()
    assert "/webhooks/telegram/***" in rec.getMessage()


@pytest.mark.parametrize("value", ["a b", "a\nb", "caf\u00e9", "a\tb", "x\x00y"])
def test_merge_rejects_secrets_that_are_not_printable_ascii(value):
    with pytest.raises(WorkflowBuilderError) as exc:
        merge_config("telegram", {}, {"bot_token": value})
    assert exc.value.status_code == 400
    assert "bot_token" in exc.value.message and value not in exc.value.message


def test_merge_trims_before_checking():
    merged = merge_config("telegram", {}, {"bot_token": "  1:ok \n"})
    assert decrypt_value(merged["bot_token"]) == "1:ok"
