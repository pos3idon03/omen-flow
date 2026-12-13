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
    assert "could not be reached" in resp.json()["detail"]
    assert "rejected" not in resp.json()["detail"]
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


async def test_telegram_status_has_no_setup_urls(client, fake_db, telegram_api):
    await connect(client, "telegram", bot_token="1:ok")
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


async def test_slack_event_key_is_masked_in_request_logs(client, fake_db, caplog):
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


# -- review fixes: access control on /channels ------------------------------------

@pytest.fixture
def as_role(monkeypatch):
    from app.features.auth.context import AuthContext

    def use(role: str, user_id: str = "role-user"):
        monkeypatch.setattr(
            AuthContext, "dev_unrestricted",
            classmethod(lambda cls: cls(unrestricted=False, user_id=user_id, platform_role=role)),
        )

    return use


async def test_viewer_can_read_shared_channels_but_not_setup_urls(client, fake_db, identity, as_role):
    created = await activate_shared_slack(client)
    cid = created.json()["id"]
    as_role("Viewer")
    listing = await client.get("/channels")
    assert listing.status_code == 200 and listing.json()[0]["setup_urls"] is None
    one = await client.get(f"/channels/{cid}")
    assert one.status_code == 200 and one.json()["setup_urls"] is None
    assert rows(fake_db)[0]["event_key"] not in listing.text + one.text


async def test_viewer_cannot_change_channels(client, fake_db, identity, as_role):
    cid = (await activate_shared_slack(client)).json()["id"]
    before = dict(rows(fake_db)[0])
    as_role("Viewer")
    calls = [
        client.post("/channels", json={"channel_type": "slack", "name": "x", "config": {}}),
        client.put(f"/channels/{cid}", json={"config": {"signing_secret": "evil"}}),
        client.delete(f"/channels/{cid}"),
        client.post(f"/channels/{cid}/activate"),
        client.post(f"/channels/{cid}/deactivate"),
    ]
    for call in calls:
        assert (await call).status_code == 403
    assert rows(fake_db) == [before]


async def test_builder_manages_shared_channels_and_sees_setup_urls(client, fake_db, identity, as_role):
    as_role("Builder")
    body = (await activate_shared_slack(client)).json()
    got = (await client.get("/channels")).json()
    assert got[0]["setup_urls"] == body["setup_urls"]
    assert (await client.post(f"/channels/{body['id']}/deactivate")).status_code == 200
    assert (await client.delete(f"/channels/{body['id']}")).status_code == 204


async def test_channels_routes_never_expose_personal_bots(client, fake_db, identity, telegram_api, as_role):
    await connect(client, "slack", bot_token="xoxb-1", signing_secret="sig")
    await activate_shared_slack(client)
    own = personal(fake_db, "slack")
    before = dict(own)
    as_role("Builder", user_id="someone-else")
    ids = [r["id"] for r in (await client.get("/channels")).json()]
    assert own["id"] not in ids and len(ids) == 1
    assert own["event_key"] not in (await client.get("/channels")).text
    for call in (
        client.get(f"/channels/{own['id']}"),
        client.put(f"/channels/{own['id']}", json={"name": "x", "config": {"signing_secret": "evil"}}),
        client.delete(f"/channels/{own['id']}"),
        client.post(f"/channels/{own['id']}/activate"),
        client.post(f"/channels/{own['id']}/deactivate"),
    ):
        assert (await call).status_code == 404
    assert personal(fake_db, "slack") == before


# -- review fixes: a new secret on a running shared bot is verified first ----------

async def test_put_with_a_bad_slack_token_changes_nothing(client, fake_db, slack_api):
    slack_api.auth_test(user_id="U1", user="omen", team_id="T1", team="Acme")
    slack_api.bad_tokens = {"xoxb-bad"}
    cid = (await activate_shared_slack(client, token="xoxb-ok")).json()["id"]
    before = dict(rows(fake_db)[0])
    resp = await client.put(f"/channels/{cid}", json={"name": "renamed", "config": {"bot_token": "xoxb-bad"}})
    assert resp.status_code == 400 and "invalid_auth" in resp.json()["detail"]
    assert "xoxb-bad" not in resp.text
    assert rows(fake_db) == [before]


async def test_put_with_a_good_slack_token_replaces_it(client, fake_db, identity):
    cid = (await activate_shared_slack(client, token="xoxb-ok")).json()["id"]
    resp = await client.put(f"/channels/{cid}", json={"name": "renamed", "config": {"bot_token": "xoxb-new"}})
    assert resp.status_code == 200, resp.text
    assert get_secret(rows(fake_db)[0], "bot_token") == "xoxb-new"
    assert rows(fake_db)[0]["name"] == "renamed" and rows(fake_db)[0]["is_active"] is True
    assert identity.tokens_checked[-1] == "xoxb-new"


async def test_put_with_a_bad_telegram_token_keeps_the_old_bot_and_webhook(client, fake_db, telegram_api):
    created = await client.post("/channels", json={
        "channel_type": "telegram", "name": "t", "config": {"bot_token": "1:ok"},
    })
    cid = created.json()["id"]
    await client.post(f"/channels/{cid}/activate")
    before = dict(rows(fake_db)[0])
    telegram_api.calls.clear()
    resp = await client.put(f"/channels/{cid}", json={"config": {"bot_token": TG_BAD}})
    assert resp.status_code == 400 and TG_BAD not in resp.text
    assert rows(fake_db)[0] == before
    assert [m for _, m, _ in telegram_api.calls] == ["setWebhook"]


async def test_put_with_a_good_telegram_token_moves_the_webhook(client, fake_db, telegram_api):
    cid = (await client.post("/channels", json={
        "channel_type": "telegram", "name": "t", "config": {"bot_token": "1:ok"},
    })).json()["id"]
    await client.post(f"/channels/{cid}/activate")
    old_key = rows(fake_db)[0]["event_key"]
    resp = await client.put(f"/channels/{cid}", json={"config": {"bot_token": "2:new"}})
    assert resp.status_code == 200, resp.text
    row = rows(fake_db)[0]
    assert get_secret(row, "bot_token") == "2:new" and row["event_key"] != old_key
    assert ("1:ok", "deleteWebhook") in [(t, m) for t, m, _ in telegram_api.calls]


async def test_put_without_a_secret_does_not_reverify(client, fake_db, identity):
    cid = (await activate_shared_slack(client)).json()["id"]
    checks = len(identity.tokens_checked)
    resp = await client.put(f"/channels/{cid}", json={"name": "n", "config": {"bot_token": "  "}})
    assert resp.status_code == 200 and len(identity.tokens_checked) == checks


# -- review fixes: no row is inserted before the credentials are verified ---------

async def test_refused_first_activation_cannot_delete_a_retry(client, fake_db, slack_api):
    slack_api.auth_test(user_id="U1", user="omen", team_id="T1", team="Acme")
    slack_api.bad_tokens = {"xoxb-bad"}
    retry_row = {
        "id": "retry", "channel_type": "slack", "name": "Slack (auto)", "user_id": "dev-local-user",
        "config": {
            "bot_token": encrypt_value("xoxb-good"), "signing_secret": encrypt_value("sig"),
            "bot_user_id": "U1", "bot_name": "omen", "team_id": "T1", "team_name": "Acme",
        },
        "llm_config_id": "llm-1", "is_active": True, "event_key": "k", "watch_resource": "k",
    }
    fired: list[bool] = []
    stored: list[dict] = []

    def retry_succeeds_meanwhile():
        # Runs while the first request waits for Slack: the retry's row is stored for real.
        fired.append(True)
        fake_db.seed("trigger_channels", dict(retry_row))
        stored.append(dict(rows(fake_db)[0]))

    slack_api.on_auth_test = retry_succeeds_meanwhile
    resp = await connect(client, "slack", bot_token="xoxb-bad", signing_secret="sig")
    assert fired == [True]
    assert resp.status_code == 400
    assert rows(fake_db) == stored and len(stored) == 1
    assert get_secret(rows(fake_db)[0], "bot_token") == "xoxb-good"


async def test_refused_first_activation_leaves_no_row(client, fake_db, slack_api, telegram_api):
    slack_api.reject("invalid_auth")
    assert (await connect(client, "slack", bot_token="xoxb-bad", signing_secret="s")).status_code == 400
    assert (await connect(client, "telegram", bot_token=TG_BAD)).status_code == 400
    assert rows(fake_db) == []


# -- review fixes: delete removes every row of the caller --------------------------

async def test_delete_removes_duplicate_rows_and_unregisters_each_active_one(client, fake_db, telegram_api):
    for i, active in enumerate((True, False, True)):
        fake_db.seed("trigger_channels", {
            "id": f"dup-{i}", "channel_type": "telegram", "name": "T", "user_id": "dev-local-user",
            "config": {"bot_token": encrypt_value(f"{i}:tok")}, "is_active": active, "event_key": f"k{i}",
        })
    fake_db.seed("trigger_channels", {
        "id": "keep", "channel_type": "telegram", "name": "T", "user_id": "someone-else", "config": {},
    })
    assert (await client.delete("/user-triggers/telegram")).status_code == 204
    assert [r["id"] for r in rows(fake_db)] == ["keep"]
    assert sorted(t for t, m, _ in telegram_api.calls if m == "deleteWebhook") == ["0:tok", "2:tok"]


# -- review fixes: malformed tokens ------------------------------------------------

@pytest.mark.parametrize("service, token", [
    ("slack", "xoxb-café"), ("slack", "xoxb-a\nb"), ("slack", "xoxb a"),
    ("telegram", "1:a\nb"), ("telegram", "1:a b"), ("telegram", "1:é"),
])
async def test_malformed_tokens_are_a_400_and_leave_nothing(client, fake_db, identity, telegram_api, service, token):
    extra = {"signing_secret": "sig"} if service == "slack" else {}
    resp = await connect(client, service, bot_token=token, **extra)
    assert resp.status_code == 400, resp.text
    assert "bot_token" in resp.json()["detail"]
    assert token not in resp.text and token.strip() not in resp.text
    assert rows(fake_db) == []
    assert identity.requests == [] and telegram_api.calls == []


async def test_malformed_signing_secret_is_a_400(client, fake_db, identity):
    resp = await connect(client, "slack", bot_token="xoxb-1", signing_secret="si g\n")
    assert resp.status_code == 400 and "signing_secret" in resp.json()["detail"]
    assert "si g" not in resp.text and rows(fake_db) == []


async def test_shared_create_and_update_reject_malformed_secrets(client, fake_db):
    r = await client.post("/channels", json={
        "channel_type": "slack", "name": "s", "config": {"bot_token": "xoxb-é"},
    })
    assert r.status_code == 400 and rows(fake_db) == []

    cid = (await client.post("/channels", json={
        "channel_type": "slack", "name": "s", "config": {"bot_token": "xoxb-1", "signing_secret": "sig"},
    })).json()["id"]
    before = dict(rows(fake_db)[0])
    for config in ({"bot_token": "xoxb-\u00e9"}, {"signing_secret": "a b"}, {"bot_token": "x\ny"}):
        put = await client.put(f"/channels/{cid}", json={"name": "renamed", "config": config})
        assert put.status_code == 400, config
    assert rows(fake_db) == [before]


async def test_a_stored_token_with_a_newline_does_not_crash_activation(client, fake_db, identity, telegram_api):
    ids = {"telegram": "11111111-1111-4111-8111-111111111111", "slack": "22222222-2222-4222-8222-222222222222"}
    for service in ("telegram", "slack"):
        fake_db.seed("trigger_channels", {
            "id": ids[service], "channel_type": service, "name": "x", "user_id": None,
            "config": {
                "bot_token": encrypt_value("1:a\nb" if service == "telegram" else "xoxb-caf\u00e9"),
                "signing_secret": encrypt_value("sig"),
            },
            "is_active": False,
        })
        resp = await client.post(f"/channels/{ids[service]}/activate")
        assert resp.status_code == 400, resp.text
        assert "a\nb" not in resp.text and "caf" not in resp.text


async def test_non_json_telegram_reply_is_a_400(client, fake_db, monkeypatch):
    transport = httpx.MockTransport(lambda r: httpx.Response(200, text="<html>gateway</html>"))
    stub = type("Stub", (), {
        "AsyncClient": functools.partial(httpx.AsyncClient, transport=transport),
        "Timeout": httpx.Timeout, "HTTPError": httpx.HTTPError,
    })
    monkeypatch.setattr(channel_manager, "httpx", stub)
    resp = await connect(client, "telegram", bot_token="1:ok")
    assert resp.status_code == 400 and "1:ok" not in resp.text
    assert rows(fake_db) == []


# -- review fixes: undo Telegram when the database write fails ---------------------

async def test_database_failure_deletes_the_new_bots_webhook_for_a_different_bot(client, fake_db, telegram_api, monkeypatch):
    await connect(client, "telegram", bot_token="1:ok")
    telegram_api.calls.clear()

    async def broken(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(channel_manager.trigger_channel_dal, "update_channel", broken)
    with pytest.raises(RuntimeError):
        await connect(client, "telegram", bot_token="2:new")
    assert [(t, m) for t, m, _ in telegram_api.calls] == [("2:new", "setWebhook"), ("2:new", "deleteWebhook")]
    assert get_secret(personal(fake_db, "telegram"), "bot_token") == "1:ok"


async def test_database_failure_on_first_activation_deletes_the_webhook(client, fake_db, telegram_api, monkeypatch):
    async def broken(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(channel_manager.trigger_channel_dal, "create_channel", broken)
    with pytest.raises(RuntimeError):
        await connect(client, "telegram", bot_token="3:new")
    assert [(t, m) for t, m, _ in telegram_api.calls] == [("3:new", "setWebhook"), ("3:new", "deleteWebhook")]


# -- review fixes: Slack error wording, other bots, user tokens ---------------------

@pytest.mark.parametrize("handler", [
    lambda r: httpx.Response(429, text=""),
    lambda r: httpx.Response(503, text="down"),
])
async def test_unreachable_slack_is_not_blamed_on_the_token(client, fake_db, monkeypatch, handler):
    from app.features.channels import slack_client

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(slack_client, "_client", lambda: httpx.AsyncClient(transport=transport))
    resp = await connect(client, "slack", bot_token="xoxb-1", signing_secret="sig")
    assert resp.status_code == 400
    assert "try again" in resp.json()["detail"] and "rejected" not in resp.json()["detail"]


async def test_a_token_for_another_bot_needs_a_new_signing_secret(client, fake_db, slack_api):
    slack_api.auth_test(user_id="U1", user="omen", team_id="T1", team="Acme")
    await connect(client, "slack", bot_token="xoxb-1", signing_secret="sig1")
    before = dict(personal(fake_db, "slack"))
    slack_api.auth_test(user_id="U2", user="other", team_id="T2", team="Other")
    refused = await connect(client, "slack", bot_token="xoxb-2")
    assert refused.status_code == 400 and "signing_secret" in refused.json()["detail"]
    assert personal(fake_db, "slack") == before
    accepted = await connect(client, "slack", bot_token="xoxb-2", signing_secret="sig2")
    assert accepted.status_code == 200, accepted.text
    row = personal(fake_db, "slack")
    assert (row["config"]["bot_user_id"], row["config"]["team_name"]) == ("U2", "Other")
    assert get_secret(row, "signing_secret") == "sig2"
    assert row["event_key"] == before["event_key"]


async def test_the_same_bot_keeps_its_signing_secret(client, fake_db, identity):
    await connect(client, "slack", bot_token="xoxb-1", signing_secret="sig1")
    assert (await connect(client, "slack", bot_token="xoxb-rotated")).status_code == 200
    assert get_secret(personal(fake_db, "slack"), "signing_secret") == "sig1"


async def test_a_user_token_is_refused(client, fake_db, slack_api):
    slack_api.auth_test(user_id="U1", user="al", team_id="T1", team="Acme")
    slack_api.bot_id = None
    resp = await connect(client, "slack", bot_token="xoxp-1", signing_secret="sig")
    assert resp.status_code == 400 and "bot token" in resp.json()["detail"].lower()
    assert rows(fake_db) == []


# -- review fixes: logging ---------------------------------------------------------

async def test_failed_webhook_removal_is_logged_without_token_or_url(fake_db, monkeypatch, caplog):
    transport = httpx.MockTransport(lambda r: httpx.Response(502, text="bad gateway"))
    stub = type("Stub", (), {
        "AsyncClient": functools.partial(httpx.AsyncClient, transport=transport),
        "Timeout": httpx.Timeout, "HTTPError": httpx.HTTPError,
    })
    monkeypatch.setattr(channel_manager, "httpx", stub)
    channel = {"id": "c1", "config": {"bot_token": encrypt_value("9:LEAKME")}}
    with caplog.at_level(logging.DEBUG):
        await channel_manager._delete_telegram_webhook(channel)
    assert "deleteWebhook failed" in caplog.text and "502" in caplog.text
    assert "LEAKME" not in caplog.text and "api.telegram.org" not in caplog.text


@pytest.mark.parametrize("raw, masked", [
    ("/webhooks/%74elegram/KEYSECRET9", "/webhooks/telegram/***"),
    ("/webhooks/%73lack/KEYSECRET9/events", "/webhooks/slack/***/events"),
    ("/webhooks/slack/%4BEYSECRET9/events?a=1", "/webhooks/slack/***/events?a=1"),
    ("/webhooks/telegram/%4BEYSECRET9", "/webhooks/telegram/***"),
])
def test_percent_encoded_webhook_paths_are_masked(raw, masked):
    from app.utils.log_masking import mask_path

    assert mask_path(raw) == masked



# -- second review: switching bots on an inactive shared channel -------------------

async def test_inactive_shared_bot_can_be_switched_with_a_new_signing_secret(client, fake_db, slack_api):
    slack_api.auth_test(user_id="U1", user="omen", team_id="T1", team="Acme")
    cid = (await activate_shared_slack(client, token="xoxb-1", secret="sig1")).json()["id"]
    key = rows(fake_db)[0]["event_key"]
    await client.post(f"/channels/{cid}/deactivate")
    put = await client.put(f"/channels/{cid}", json={"config": {"bot_token": "xoxb-2", "signing_secret": "sig2"}})
    assert put.status_code == 200, put.text
    config = rows(fake_db)[0]["config"]
    assert not {"bot_user_id", "bot_name", "team_id", "team_name"} & set(config)
    slack_api.auth_test(user_id="U2", user="other", team_id="T2", team="Other")
    act = await client.post(f"/channels/{cid}/activate")
    assert act.status_code == 200, act.text
    row = rows(fake_db)[0]
    assert (row["config"]["bot_user_id"], row["config"]["team_name"]) == ("U2", "Other")
    assert get_secret(row, "signing_secret") == "sig2" and row["event_key"] == key


async def test_inactive_shared_bot_with_only_a_new_token_for_another_bot_is_refused(client, fake_db, slack_api):
    slack_api.auth_test(user_id="U1", user="omen", team_id="T1", team="Acme")
    cid = (await activate_shared_slack(client, token="xoxb-1", secret="sig1")).json()["id"]
    await client.post(f"/channels/{cid}/deactivate")
    await client.put(f"/channels/{cid}", json={"config": {"bot_token": "xoxb-2"}})
    assert rows(fake_db)[0]["config"]["bot_user_id"] == "U1"
    slack_api.auth_test(user_id="U2", user="other", team_id="T2", team="Other")
    act = await client.post(f"/channels/{cid}/activate")
    assert act.status_code == 400
    assert "different Slack bot" in act.json()["detail"] and "signing_secret" in act.json()["detail"]
    assert rows(fake_db)[0]["is_active"] is False


async def test_inactive_put_with_a_blank_secret_keeps_the_identity(client, fake_db, identity):
    cid = (await activate_shared_slack(client)).json()["id"]
    await client.post(f"/channels/{cid}/deactivate")
    await client.put(f"/channels/{cid}", json={"config": {"bot_token": "xoxb-2", "signing_secret": "  "}})
    assert rows(fake_db)[0]["config"]["bot_user_id"] == "U1"


# -- second review: log lines stay intact ------------------------------------------

@pytest.mark.parametrize("raw", [
    "/x%0AINFO:%20forged", "/x%0D%0Aforged", "/x%1B[31mforged", "/x\nINFO: forged", "/x\x1b[0m",
])
def test_mask_path_never_outputs_control_characters_on_normal_paths(raw):
    from app.utils.log_masking import mask_path

    out = mask_path(raw)
    assert not any(ord(c) < 32 or ord(c) == 127 for c in out)
    if "%" in raw and "\n" not in raw and "\x1b" not in raw:
        assert out == raw


@pytest.mark.parametrize("raw", [
    "/webhooks/slack/KEYSECRET9%0AINFO:%20forged/events",
    "/webhooks/slack/KEYSECRET9/events%0D%0Aforged",
    "/webhooks/slack/KEYSECRET9/%1B[31mforged",
    "/webhooks/slack/KEYSECRET9/events?x=%0Aforged",
    "/webhooks/telegram/KEYSECRET9%0AINFO:%20forged",
    "/webhooks/telegram/KEYSECRET9?x=%1B",
    "/webhooks/slack/KEYSECRET9\nforged/events",
    "/webhooks/%74elegram/KEYSECRET9\r\nforged",
])
def test_mask_path_never_outputs_control_characters_on_webhook_paths(raw):
    from app.utils.log_masking import mask_path

    out = mask_path(raw)
    assert out.startswith(("/webhooks/slack/***", "/webhooks/telegram/***"))
    assert not any(ord(c) < 32 or ord(c) == 127 for c in out)
    assert "KEYSECRET9" not in out and "forged" not in out.replace("%0Aforged", "")


def test_mask_path_keeps_known_slack_routes_and_safe_queries():
    from app.utils.log_masking import mask_path

    assert mask_path("/webhooks/slack/K/events?a=1") == "/webhooks/slack/***/events?a=1"
    assert mask_path("/webhooks/slack/K/interactivity") == "/webhooks/slack/***/interactivity"


async def test_a_forged_path_cannot_write_a_fake_log_line(client, fake_db, caplog):
    with caplog.at_level(logging.DEBUG):
        await client.get("/x%0AINFO:%20forged")
        await client.post("/webhooks/slack/KEYSECRET9%0AINFO:%20forged/events", json={})
    for record in caplog.records:
        msg = record.getMessage()
        assert "\n" not in msg and "\x1b" not in msg and "\r" not in msg
    assert "KEYSECRET9" not in caplog.text


# -- second review: Telegram keeps its webhook key for the same bot -----------------

def _telegram_calls(api, *methods):
    return [(t, m) for t, m, _ in api.calls if not methods or m in methods]


async def test_rotated_token_for_the_same_bot_keeps_the_key_and_the_webhook(client, fake_db, telegram_api):
    await connect(client, "telegram", bot_token="1:old")
    key = personal(fake_db, "telegram")["event_key"]
    telegram_api.calls.clear()
    assert (await connect(client, "telegram", bot_token="1:rotated")).status_code == 200
    assert personal(fake_db, "telegram")["event_key"] == key
    assert telegram_api.calls[0][2]["secret_token"] == key
    assert _telegram_calls(telegram_api) == [("1:rotated", "setWebhook")]


async def test_reactivation_keeps_the_telegram_key(client, fake_db, telegram_api):
    await connect(client, "telegram", bot_token="1:ok")
    key = personal(fake_db, "telegram")["event_key"]
    await client.post("/user-triggers/telegram/deactivate")
    await connect(client, "telegram")
    assert personal(fake_db, "telegram")["event_key"] == key


async def test_a_different_telegram_bot_gets_a_new_key_and_the_old_webhook_goes(client, fake_db, telegram_api):
    await connect(client, "telegram", bot_token="1:old")
    key = personal(fake_db, "telegram")["event_key"]
    telegram_api.calls.clear()
    await connect(client, "telegram", bot_token="2:new")
    assert personal(fake_db, "telegram")["event_key"] != key
    assert _telegram_calls(telegram_api) == [("2:new", "setWebhook"), ("1:old", "deleteWebhook")]


async def test_an_unreadable_old_token_means_a_new_key_and_no_delete(client, fake_db, telegram_api):
    fake_db.seed("trigger_channels", {
        "id": "c-1", "channel_type": "telegram", "name": "T", "user_id": "dev-local-user",
        "config": {"bot_token": "not-a-valid-ciphertext"}, "is_active": True, "event_key": "oldkey",
    })
    resp = await connect(client, "telegram", bot_token="3:fresh")
    assert resp.status_code == 200, resp.text
    assert personal(fake_db, "telegram")["event_key"] != "oldkey"
    assert _telegram_calls(telegram_api) == [("3:fresh", "setWebhook")]


async def test_same_bot_database_failure_needs_no_rollback(client, fake_db, telegram_api, monkeypatch):
    await connect(client, "telegram", bot_token="1:ok")
    telegram_api.calls.clear()

    async def broken(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(channel_manager.trigger_channel_dal, "update_channel", broken)
    with pytest.raises(RuntimeError):
        await connect(client, "telegram", bot_token="1:rotated")
    assert _telegram_calls(telegram_api) == [("1:rotated", "setWebhook")]


async def test_a_timeout_on_a_new_bots_set_webhook_deletes_its_webhook(client, fake_db, telegram_api):
    def slow(token, method):
        if (token, method) == ("3:slow", "setWebhook"):
            raise httpx.ReadTimeout("slow")

    telegram_api.on_call = slow
    resp = await connect(client, "telegram", bot_token="3:slow")
    assert resp.status_code == 400 and "3:slow" not in resp.text
    assert _telegram_calls(telegram_api) == [("3:slow", "setWebhook"), ("3:slow", "deleteWebhook")]
    assert rows(fake_db) == []


async def test_an_unreadable_reply_on_a_new_bots_set_webhook_deletes_its_webhook(client, fake_db, monkeypatch):
    calls: list[str] = []

    def handler(request):
        calls.append(request.url.path.rsplit("/", 1)[1])
        if calls[-1] == "setWebhook":
            return httpx.Response(200, text="<html>")
        return httpx.Response(200, json={"ok": True})

    stub = type("Stub", (), {
        "AsyncClient": functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(handler)),
        "Timeout": httpx.Timeout, "HTTPError": httpx.HTTPError,
    })
    monkeypatch.setattr(channel_manager, "httpx", stub)
    assert (await connect(client, "telegram", bot_token="4:odd")).status_code == 400
    assert calls == ["setWebhook", "deleteWebhook"]


async def test_a_refused_set_webhook_deletes_nothing(client, fake_db, telegram_api):
    assert (await connect(client, "telegram", bot_token=TG_BAD)).status_code == 400
    assert _telegram_calls(telegram_api) == [(TG_BAD, "setWebhook")]


# -- second review: Slack outages reported as ok:false ------------------------------

@pytest.mark.parametrize("code", [
    "service_unavailable", "internal_error", "fatal_error", "request_timeout", "ratelimited", "rate_limited",
])
async def test_slack_outage_codes_are_not_blamed_on_the_token(client, fake_db, slack_api, code):
    slack_api.reject(code)
    resp = await connect(client, "slack", bot_token="xoxb-1", signing_secret="sig")
    assert resp.status_code == 400
    assert "try again" in resp.json()["detail"] and "rejected" not in resp.json()["detail"]


# -- third review: a changed Telegram bot never inherits the old key ---------------

def _tg_update(text="hi"):
    return {"update_id": 1, "message": {
        "message_id": 7, "from": {"id": 42, "is_bot": False, "username": "a"},
        "chat": {"id": 1001, "type": "private"}, "text": text,
    }}


def _fail_delete_webhook(api):
    def on_call(token, method):
        if method == "deleteWebhook":
            raise httpx.ConnectError("down")

    api.on_call = on_call


async def _shared_telegram(client, token="1:old"):
    cid = (await client.post("/channels", json={
        "channel_type": "telegram", "name": "t", "config": {"bot_token": token},
    })).json()["id"]
    assert (await client.post(f"/channels/{cid}/activate")).status_code == 200
    return cid


async def test_another_bot_put_on_an_inactive_channel_cannot_inherit_the_old_key(
    client, fake_db, telegram_api, fake_redis,
):
    cid = await _shared_telegram(client, "1:old")
    old_key = rows(fake_db)[0]["event_key"]
    _fail_delete_webhook(telegram_api)  # bot A's webhook survives the deactivation
    assert (await client.post(f"/channels/{cid}/deactivate")).status_code == 200
    telegram_api.on_call = None

    assert (await client.put(f"/channels/{cid}", json={"config": {"bot_token": "2:new"}})).status_code == 200
    assert (await client.post(f"/channels/{cid}/activate")).status_code == 200
    new_key = rows(fake_db)[0]["event_key"]
    assert new_key and new_key != old_key

    refused = await client.post(f"/webhooks/telegram/{old_key}", json=_tg_update())
    assert refused.json()["status"] == "ignored" and fake_redis.jobs == []
    accepted = await client.post(f"/webhooks/telegram/{new_key}", json=_tg_update())
    assert accepted.json()["status"] != "ignored" and len(fake_redis.jobs) == 1


async def test_the_key_is_cleared_by_the_put_itself(client, fake_db, telegram_api):
    cid = await _shared_telegram(client, "1:old")
    await client.post(f"/channels/{cid}/deactivate")
    await client.put(f"/channels/{cid}", json={"config": {"bot_token": "2:new"}})
    assert rows(fake_db)[0]["event_key"] is None and rows(fake_db)[0]["watch_resource"] is None


async def test_a_rotated_token_of_the_same_bot_keeps_the_key_on_an_inactive_put(client, fake_db, telegram_api):
    cid = await _shared_telegram(client, "1:old")
    key = rows(fake_db)[0]["event_key"]
    await client.post(f"/channels/{cid}/deactivate")
    await client.put(f"/channels/{cid}", json={"name": "n", "config": {"bot_token": "1:rotated"}})
    assert rows(fake_db)[0]["event_key"] == key
    await client.post(f"/channels/{cid}/activate")
    assert rows(fake_db)[0]["event_key"] == key


async def test_an_unreadable_stored_token_clears_the_key_on_an_inactive_put(client, fake_db, telegram_api):
    cid = "33333333-3333-4333-8333-333333333333"
    fake_db.seed("trigger_channels", {
        "id": cid, "channel_type": "telegram", "name": "T", "user_id": None,
        "config": {"bot_token": "garbage"}, "is_active": False, "event_key": "oldkey", "watch_resource": "oldkey",
    })
    await client.put(f"/channels/{cid}", json={"config": {"bot_token": "1:new"}})
    assert rows(fake_db)[0]["event_key"] is None


async def test_a_put_without_a_new_token_keeps_the_key(client, fake_db, telegram_api):
    cid = await _shared_telegram(client, "1:old")
    key = rows(fake_db)[0]["event_key"]
    await client.post(f"/channels/{cid}/deactivate")
    await client.put(f"/channels/{cid}", json={"name": "renamed", "config": {"bot_token": " "}})
    assert rows(fake_db)[0]["event_key"] == key


async def test_activating_an_inactive_row_with_another_bots_token_gets_a_new_key(
    client, fake_db, telegram_api, fake_redis,
):
    await connect(client, "telegram", bot_token="1:old")
    old_key = personal(fake_db, "telegram")["event_key"]
    _fail_delete_webhook(telegram_api)
    await client.post("/user-triggers/telegram/deactivate")
    telegram_api.on_call = None
    assert (await connect(client, "telegram", bot_token="2:new")).status_code == 200
    new_key = personal(fake_db, "telegram")["event_key"]
    assert new_key != old_key
    assert (await client.post(f"/webhooks/telegram/{old_key}", json=_tg_update())).json()["status"] == "ignored"
    assert fake_redis.jobs == []


async def test_same_bot_without_a_stored_key_is_cleaned_up_after_an_unknown_outcome(client, fake_db, telegram_api):
    fake_db.seed("trigger_channels", {
        "id": "c-1", "channel_type": "telegram", "name": "T", "user_id": "dev-local-user",
        "config": {"bot_token": encrypt_value("1:old")}, "is_active": False, "event_key": None,
    })

    def slow(token, method):
        if (token, method) == ("1:rotated", "setWebhook"):
            raise httpx.ReadTimeout("slow")

    telegram_api.on_call = slow
    assert (await connect(client, "telegram", bot_token="1:rotated")).status_code == 400
    assert _telegram_calls(telegram_api) == [("1:rotated", "setWebhook"), ("1:rotated", "deleteWebhook")]


async def test_same_bot_with_a_key_is_not_deleted_after_an_unknown_outcome(client, fake_db, telegram_api):
    await connect(client, "telegram", bot_token="1:old")
    telegram_api.calls.clear()

    def slow(token, method):
        if method == "setWebhook":
            raise httpx.ReadTimeout("slow")

    telegram_api.on_call = slow
    assert (await connect(client, "telegram", bot_token="1:rotated")).status_code == 400
    assert _telegram_calls(telegram_api) == [("1:rotated", "setWebhook")]


@pytest.mark.parametrize("char", ["\x85", "\x9b", " ", "é", "\x00", "\x7f", "\x1b"])
def test_mask_path_escapes_everything_outside_printable_ascii(char):
    from app.utils.log_masking import mask_path

    for raw in (f"/x{char}INFO", f"/webhooks/slack/K/events?q=a{char}b", f"/webhooks/telegram/K{char}x"):
        out = mask_path(raw)
        assert all(" " <= c <= "~" for c in out), (raw, out)
