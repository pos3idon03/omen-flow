"""Connecting Slack and Telegram bots by token, from the shared and personal routes."""

import functools
import logging

import httpx
import pytest

from app.features.channels import channel_manager
from app.features.channels.channel_secrets import get_secret
from app.utils.encryption import encrypt_value

TG_BAD = "bad:token"


@pytest.fixture
def telegram_api(monkeypatch):
    """Telegram Bot API stand-in. Tokens in ``bad_tokens`` are refused."""

    class API:
        def __init__(self):
            self.calls: list[tuple[str, str, dict]] = []  # (token, method, json body)
            self.bad_tokens = {TG_BAD}
            self.on_call = None

    api = API()

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        _, bot_and_method = request.url.path.split("/bot", 1)
        token, method = bot_and_method.rsplit("/", 1)
        body = json.loads(request.content) if request.content else {}
        api.calls.append((token, method, body))
        if api.on_call:
            api.on_call(token, method)
        if token in api.bad_tokens:
            return httpx.Response(200, json={"ok": False, "description": f"Unauthorized {token}"})
        return httpx.Response(200, json={"ok": True})

    stub = type("Stub", (), {
        "AsyncClient": functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(handler)),
        "Timeout": httpx.Timeout,
        "HTTPError": httpx.HTTPError,
    })
    monkeypatch.setattr(channel_manager, "httpx", stub)
    return api


@pytest.fixture(autouse=True)
def _llm(monkeypatch):
    from app.routes import user_triggers

    async def primary(kind):
        return {"id": "llm-1"}

    monkeypatch.setattr(user_triggers, "get_system_llm_config", primary)


@pytest.fixture
def identity(slack_api):
    slack_api.auth_test(user_id="U1", user="omen", team_id="T1", team="Acme")
    return slack_api


async def activate_shared_slack(client, token="xoxb-1", secret="sig", **extra):
    config = {"bot_token": token, **({"signing_secret": secret} if secret else {}), **extra}
    created = await client.post("/channels", json={"channel_type": "slack", "name": "s", "config": config})
    assert created.status_code == 201, created.text
    return await client.post(f"/channels/{created.json()['id']}/activate")


def rows(fake_db):
    return fake_db.tables.get("trigger_channels", [])


def personal(fake_db, service):
    return next(r for r in rows(fake_db) if r["channel_type"] == service and r.get("user_id"))


def urls(key):
    return {
        "events": f"https://omen.example/webhooks/slack/{key}/events",
        "interactivity": f"https://omen.example/webhooks/slack/{key}/interactivity",
    }


# -- shared route ----------------------------------------------------------------

async def test_activation_returns_setup_urls(client, fake_db, identity):
    resp = await activate_shared_slack(client, token="xoxb-1", secret="sig")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    key = body["setup_urls"]["events"].split("/")[-2]
    assert body["setup_urls"] == urls(key)
    assert rows(fake_db)[0]["event_key"] == key
    assert identity.tokens_checked == ["xoxb-1"]


async def test_event_key_is_long_random_and_per_channel(client, fake_db, identity):
    first = (await activate_shared_slack(client)).json()["setup_urls"]["events"].split("/")[-2]
    second = (await activate_shared_slack(client)).json()["setup_urls"]["events"].split("/")[-2]
    assert first != second
    assert len(first) >= 32 and first.isascii() and "/" not in first


async def test_identity_is_stored_by_the_server_only(client, fake_db, identity):
    resp = await activate_shared_slack(
        client, bot_name="forged", team_name="forged", bot_user_id="forged", team_id="forged",
    )
    assert resp.status_code == 200
    config = rows(fake_db)[0]["config"]
    assert (config["bot_user_id"], config["bot_name"]) == ("U1", "omen")
    assert (config["team_id"], config["team_name"]) == ("T1", "Acme")
    assert get_secret(rows(fake_db)[0], "bot_token") == "xoxb-1"
    assert get_secret(rows(fake_db)[0], "signing_secret") == "sig"
    assert "xoxb-1" not in str(config) and "sig" not in str(config.get("signing_secret"))


async def test_reactivation_keeps_the_same_urls(client, fake_db, identity):
    first = (await activate_shared_slack(client)).json()
    cid = first["id"]
    off = await client.post(f"/channels/{cid}/deactivate")
    assert off.status_code == 200 and off.json()["is_active"] is False
    assert rows(fake_db)[0]["event_key"] == first["setup_urls"]["events"].split("/")[-2]
    again = await client.post(f"/channels/{cid}/activate")
    assert again.json()["setup_urls"] == first["setup_urls"]


async def test_channel_reads_carry_setup_urls_for_slack_only(client, fake_db, identity, telegram_api):
    body = (await activate_shared_slack(client)).json()
    got = (await client.get(f"/channels/{body['id']}")).json()
    assert got["setup_urls"] == body["setup_urls"]
    assert got["config"]["bot_name"] == "omen"
    tg = await client.post("/channels", json={
        "channel_type": "telegram", "name": "t", "config": {"bot_token": "1:a"},
    })
    await client.post(f"/channels/{tg.json()['id']}/activate")
    listing = {c["channel_type"]: c for c in (await client.get("/channels")).json()}
    assert listing["telegram"]["setup_urls"] is None
    key = next(r for r in rows(fake_db) if r["channel_type"] == "telegram")["event_key"]
    assert f"/telegram/{key}" not in (await client.get("/channels")).text


async def test_bad_token_is_explained(client, fake_db, slack_api):
    slack_api.reject("invalid_auth")
    resp = await activate_shared_slack(client, token="xoxb-SECRETBAD")
    assert resp.status_code == 400
    assert "invalid_auth" in resp.json()["detail"]
    assert "xoxb-SECRETBAD" not in resp.text
    assert rows(fake_db)[0]["is_active"] is False
    assert not rows(fake_db)[0].get("event_key")


async def test_slack_outage_is_a_clear_400_without_secrets(client, fake_db, monkeypatch):
    from app.features.channels import slack_client

    def boom(request):
        raise httpx.ConnectError("cannot reach xoxb-SECRETBAD")

    transport = httpx.MockTransport(boom)
    monkeypatch.setattr(slack_client, "_client", lambda: httpx.AsyncClient(transport=transport))
    resp = await activate_shared_slack(client, token="xoxb-SECRETBAD")
    assert resp.status_code == 400
    assert "request_failed" in resp.json()["detail"]
    assert "xoxb-SECRETBAD" not in resp.text


@pytest.mark.parametrize("base", ["", "http://omen.example", "omen.example"])
async def test_missing_public_url_is_explained_for_slack(client, fake_db, identity, monkeypatch, base):
    monkeypatch.setenv("WEBHOOK_BASE_URL", base)
    resp = await activate_shared_slack(client)
    assert resp.status_code == 400
    assert "WEBHOOK_BASE_URL" in resp.json()["detail"] and "HTTPS" in resp.json()["detail"]
    assert rows(fake_db)[0]["is_active"] is False
    assert identity.requests == []


@pytest.mark.parametrize("base", ["", "http://omen.example"])
async def test_missing_public_url_is_explained_for_telegram(client, fake_db, telegram_api, monkeypatch, base):
    monkeypatch.setenv("WEBHOOK_BASE_URL", base)
    resp = await client.post("/user-triggers/telegram/activate", json={"bot_token": "1:a"})
    assert resp.status_code == 400
    assert "WEBHOOK_BASE_URL" in resp.json()["detail"] and "HTTPS" in resp.json()["detail"]
    assert telegram_api.calls == []


async def test_base_url_is_read_when_activating(client, fake_db, identity, monkeypatch):
    monkeypatch.setenv("WEBHOOK_BASE_URL", "https://other.example/")
    body = (await activate_shared_slack(client)).json()
    assert body["setup_urls"]["events"].startswith("https://other.example/webhooks/slack/")
    assert "//webhooks" not in body["setup_urls"]["events"]


async def test_missing_signing_secret_is_rejected(client, fake_db, identity):
    resp = await activate_shared_slack(client, secret=None)
    assert resp.status_code == 400
    assert "signing_secret" in resp.json()["detail"]
    assert rows(fake_db)[0]["is_active"] is False
    assert identity.requests == []


# -- personal route --------------------------------------------------------------

async def connect(client, service, **body):
    return await client.post(f"/user-triggers/{service}/activate", json=body)


async def test_personal_slack_connects_and_returns_urls(client, fake_db, identity):
    resp = await connect(client, "slack", bot_token="xoxb-1", signing_secret="sig")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    key = personal(fake_db, "slack")["event_key"]
    assert body["setup_urls"] == urls(key)
    assert body["is_active"] is True and body["connected"] is True
    assert (body["bot_name"], body["team_name"]) == ("omen", "Acme")
    assert "xoxb-1" not in resp.text and "sig" not in resp.text.replace("signing", "")


async def test_personal_slack_needs_both_secrets(client, fake_db, identity):
    r1 = await connect(client, "slack", bot_token="xoxb-1")
    assert r1.status_code == 400 and "signing_secret" in r1.json()["detail"]
    r2 = await connect(client, "slack", signing_secret="sig")
    assert r2.status_code == 400 and "bot token" in r2.json()["detail"].lower()
    assert rows(fake_db) == []


async def test_status_shows_connection_details(client, fake_db, identity, telegram_api):
    first = (await client.get("/user-triggers/status")).json()["triggers"]
    assert [(t["service"], t["connected"], t["is_active"], t["setup_urls"]) for t in first] == [
        ("telegram", False, False, None), ("slack", False, False, None),
    ]
    await connect(client, "slack", bot_token="xoxb-1", signing_secret="sig")
    slack = (await client.get("/user-triggers/status")).json()["triggers"][1]
    assert slack["connected"] is True and slack["is_active"] is True
    assert (slack["bot_name"], slack["team_name"]) == ("omen", "Acme")
    assert slack["setup_urls"] == urls(personal(fake_db, "slack")["event_key"])
    assert "xoxb-1" not in str((await client.get("/user-triggers/status")).text)


@pytest.mark.parametrize("service", ["telegram", "slack"])
async def test_new_token_replaces_the_old_one(client, fake_db, identity, telegram_api, service):
    extra = {"signing_secret": "sig"} if service == "slack" else {}
    await connect(client, service, bot_token="1:old" if service == "telegram" else "xoxb-old", **extra)
    key = personal(fake_db, service)["event_key"]
    new = "2:new" if service == "telegram" else "xoxb-new"
    resp = await connect(client, service, bot_token=new)
    assert resp.status_code == 200, resp.text
    row = personal(fake_db, service)
    assert get_secret(row, "bot_token") == new
    assert row["is_active"] is True
    assert len([r for r in rows(fake_db) if r["channel_type"] == service]) == 1
    if service == "slack":
        assert identity.tokens_checked == ["xoxb-old", "xoxb-new"]
        assert row["event_key"] == key
        assert get_secret(row, "signing_secret") == "sig"
    else:
        assert ("2:new", "setWebhook") in [(t, m) for t, m, _ in telegram_api.calls]
        # the replaced bot no longer points at this server
        assert ("1:old", "deleteWebhook") in [(t, m) for t, m, _ in telegram_api.calls]


async def test_new_token_on_an_inactive_channel_is_used(client, fake_db, identity, telegram_api):
    """Migration 078 clears old Telegram tokens: the user must be able to reconnect."""
    fake_db.seed("trigger_channels", {
        "id": "c-1", "channel_type": "telegram", "name": "T", "user_id": "dev-local-user",
        "config": {}, "is_active": False,
    })
    resp = await connect(client, "telegram", bot_token="5:fresh")
    assert resp.status_code == 200, resp.text
    row = personal(fake_db, "telegram")
    assert get_secret(row, "bot_token") == "5:fresh" and row["is_active"] is True
    assert row["llm_config_id"] == "llm-1"
    assert [(t, m) for t, m, _ in telegram_api.calls] == [("5:fresh", "setWebhook")]


async def test_wrong_first_token_can_be_replaced(client, fake_db, identity, telegram_api):
    first = await connect(client, "telegram", bot_token=TG_BAD)
    assert first.status_code == 400 and TG_BAD not in first.text
    assert not any(r.get("is_active") for r in rows(fake_db))
    retry = await connect(client, "telegram", bot_token="7:good")
    assert retry.status_code == 200, retry.text
    assert get_secret(personal(fake_db, "telegram"), "bot_token") == "7:good"


async def test_wrong_first_slack_token_can_be_replaced(client, fake_db, slack_api):
    slack_api.auth_test(user_id="U1", user="omen", team_id="T1", team="Acme")
    slack_api.bad_tokens = {"xoxb-bad"}
    first = await connect(client, "slack", bot_token="xoxb-bad", signing_secret="sig")
    assert first.status_code == 400 and "invalid_auth" in first.json()["detail"]
    assert "xoxb-bad" not in first.text
    retry = await connect(client, "slack", bot_token="xoxb-good", signing_secret="sig")
    assert retry.status_code == 200, retry.text
    assert get_secret(personal(fake_db, "slack"), "bot_token") == "xoxb-good"


async def test_bad_replacement_token_keeps_the_working_connection(client, fake_db, slack_api, telegram_api):
    slack_api.auth_test(user_id="U1", user="omen", team_id="T1", team="Acme")
    slack_api.bad_tokens = {"xoxb-bad"}
    await connect(client, "slack", bot_token="xoxb-ok", signing_secret="sig")
    await connect(client, "telegram", bot_token="1:ok")
    before = {s: dict(personal(fake_db, s)) for s in ("slack", "telegram")}

    bad_slack = await connect(client, "slack", bot_token="xoxb-bad")
    bad_tg = await connect(client, "telegram", bot_token=TG_BAD)
    assert bad_slack.status_code == 400 and bad_tg.status_code == 400
    for service in ("slack", "telegram"):
        assert personal(fake_db, service) == before[service]
    assert get_secret(personal(fake_db, "slack"), "bot_token") == "xoxb-ok"
    assert get_secret(personal(fake_db, "telegram"), "bot_token") == "1:ok"
    assert ("1:ok", "deleteWebhook") not in [(t, m) for t, m, _ in telegram_api.calls]


async def test_reconnecting_without_a_token_does_not_touch_an_active_bot(client, fake_db, identity, telegram_api):
    await connect(client, "telegram", bot_token="1:ok")
    calls = len(telegram_api.calls)
    resp = await connect(client, "telegram")
    assert resp.status_code == 200 and resp.json()["is_active"] is True
    assert len(telegram_api.calls) == calls


async def test_same_token_again_keeps_the_webhook(client, fake_db, identity, telegram_api):
    await connect(client, "telegram", bot_token="1:ok")
    await connect(client, "telegram", bot_token="1:ok")
    assert ("1:ok", "deleteWebhook") not in [(t, m) for t, m, _ in telegram_api.calls]


async def test_inactive_channel_without_a_token_reactivates_with_the_stored_one(client, fake_db, identity):
    await connect(client, "slack", bot_token="xoxb-1", signing_secret="sig")
    await client.post("/user-triggers/slack/deactivate")
    key = personal(fake_db, "slack")["event_key"]
    resp = await connect(client, "slack")
    assert resp.status_code == 200 and resp.json()["setup_urls"] == urls(key)


async def test_token_without_a_stored_signing_secret_is_rejected(client, fake_db, identity):
    fake_db.seed("trigger_channels", {
        "id": "c-1", "channel_type": "slack", "name": "S", "user_id": "dev-local-user",
        "config": {"bot_token": encrypt_value("xoxb-1")}, "is_active": False,
    })
    resp = await connect(client, "slack")
    assert resp.status_code == 400 and "signing_secret" in resp.json()["detail"]


async def test_telegram_keeps_a_fresh_webhook_secret_each_time(client, fake_db, telegram_api):
    await connect(client, "telegram", bot_token="1:ok")
    first = personal(fake_db, "telegram")["event_key"]
    await client.post("/user-triggers/telegram/deactivate")
    await connect(client, "telegram")
    second = personal(fake_db, "telegram")["event_key"]
    assert first and second and first != second
    status = (await client.get("/user-triggers/status")).json()["triggers"][0]
    assert status["setup_urls"] is None


# -- delete ----------------------------------------------------------------------

async def test_delete_removes_the_users_own_bot(client, fake_db, identity):
    await connect(client, "slack", bot_token="xoxb-1", signing_secret="sig")
    resp = await client.delete("/user-triggers/slack")
    assert resp.status_code == 204
    assert rows(fake_db) == []
    assert (await client.delete("/user-triggers/slack")).status_code == 404


async def test_delete_unregisters_the_telegram_webhook_first(client, fake_db, telegram_api):
    await connect(client, "telegram", bot_token="1:ok")
    seen_rows: list[int] = []
    telegram_api.on_call = lambda token, method: seen_rows.append(len(rows(fake_db)))
    assert (await client.delete("/user-triggers/telegram")).status_code == 204
    assert [(t, m) for t, m, _ in telegram_api.calls][-1] == ("1:ok", "deleteWebhook")
    assert seen_rows == [1]  # the row still existed when the webhook was removed
    assert rows(fake_db) == []


async def test_user_cannot_delete_someone_elses_bot(client, fake_db, identity):
    fake_db.seed("trigger_channels", {
        "id": "other", "channel_type": "slack", "name": "S", "user_id": "someone-else",
        "config": {}, "is_active": False,
    })
    resp = await client.delete("/user-triggers/slack")
    assert resp.status_code == 404
    assert [r["id"] for r in rows(fake_db)] == ["other"]


async def test_delete_never_matches_a_shared_channel(client, fake_db, identity, telegram_api):
    await activate_shared_slack(client)
    fake_db.seed("trigger_channels", {
        "id": "shared-tg", "channel_type": "telegram", "name": "T", "user_id": None,
        "config": {"bot_token": encrypt_value("9:shared")}, "is_active": True, "event_key": "k",
    })
    assert (await client.delete("/user-triggers/slack")).status_code == 404
    assert (await client.delete("/user-triggers/telegram")).status_code == 404
    assert len(rows(fake_db)) == 2
    assert telegram_api.calls == []


async def test_delete_ignores_an_id_from_the_client(client, fake_db, identity):
    fake_db.seed("trigger_channels", {
        "id": "other", "channel_type": "slack", "name": "S", "user_id": "someone-else", "config": {},
    })
    resp = await client.delete("/user-triggers/slack", params={"id": "other", "channel_id": "other"})
    assert resp.status_code == 404
    assert len(rows(fake_db)) == 1


async def test_delete_rejects_unknown_services(client, fake_db):
    assert (await client.delete("/user-triggers/gmail")).status_code == 400


async def test_delete_without_a_user_matches_nothing(client, fake_db, monkeypatch):
    from app.features.auth.context import AuthContext
    from app.features.auth.dependencies import require_platform_user_dep
    from app.main import app

    app.dependency_overrides[require_platform_user_dep] = lambda: AuthContext(
        unrestricted=True, user_id=None,
    )
    fake_db.seed("trigger_channels", {
        "id": "shared", "channel_type": "slack", "name": "S", "user_id": None, "config": {},
    })
    resp = await client.delete("/user-triggers/slack")
    assert resp.status_code in (401, 403)
    assert len(rows(fake_db)) == 1


# -- logs ------------------------------------------------------------------------

def test_slack_event_key_is_masked_in_paths():
    from app.utils.log_masking import mask_path

    assert mask_path("/webhooks/slack/KEY123/events") == "/webhooks/slack/***/events"
    assert mask_path("/webhooks/slack/KEY123/interactivity?x=1") == "/webhooks/slack/***/interactivity?x=1"
    assert mask_path("/webhooks/slack/KEY123") == "/webhooks/slack/***"
    assert mask_path("/webhooks/telegram/abc") == "/webhooks/telegram/***"
    assert mask_path("/channels/slack/x") == "/channels/slack/x"


async def test_slack_event_key_is_masked_in_request_logs(client, caplog):
    with caplog.at_level(logging.DEBUG):
        await client.post("/webhooks/slack/KEYSECRET9/events", json={})
    assert "KEYSECRET9" not in caplog.text
    assert "/webhooks/slack/***/events" in caplog.text


def test_uvicorn_access_log_masks_the_slack_key():
    from app.utils.log_masking import MaskWebhookPathFilter

    rec = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "POST", "/webhooks/slack/KEYSECRET9/events", "1.1", 200), None,
    )
    MaskWebhookPathFilter().filter(rec)
    assert "KEYSECRET9" not in rec.getMessage()


async def test_activation_logs_do_not_hold_secrets(client, fake_db, slack_api, caplog):
    slack_api.reject("invalid_auth")
    with caplog.at_level(logging.DEBUG):
        await activate_shared_slack(client, token="xoxb-LEAKCHECK", secret="sigLEAKCHECK")
    assert "LEAKCHECK" not in caplog.text
