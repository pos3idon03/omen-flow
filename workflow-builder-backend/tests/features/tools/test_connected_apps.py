"""Connected apps: an admin turns one on, each person connects an account of their own, and a run uses only the account of
whom it acts for. Against a server on this computer that answers as Composio does."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import tool_dal
from app.features.scheduler import scheduler_loop
from app.features.tools.connected_apps import composio, flow
from app.features.tools.connected_apps.catalogue import ALWAYS, APPS, READS, WRITES, definitions
from app.features.tools.loaders.composio import load_connected_app
from app.utils.encryption import decrypt_value
from app.utils.errors import ToolNotConfiguredError
from app.utils.tool_outcome import changes_outside
from tests.features.tools.composio_server import KEY
from tests.features.tools.connected_gmail import ADMIN, ANN, BOB, GMAIL, begin, connect, gmail, server  # noqa: F401  fixtures

SEARCH, SEND = "GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"
MAIL = {"recipient_email": "x@example.com", "subject": "Hi", "body": "Hello"}


async def tools_of(who: str) -> dict:
    return {tool.name: tool for tool in await load_connected_app({"id": GMAIL}, user_id=who)}


async def use(who: str, slug: str = SEARCH, **arguments) -> str:
    return await (await tools_of(who))[slug.lower()].ainvoke(arguments)


def connection(fake_db, who: str) -> dict:
    return next(row for row in fake_db.rows("composio_connections") if row["user_id"] == who)


# -- What an admin does ----------------------------------------------------------------------------------------------


async def test_without_a_key_there_is_nothing_and_nobody_is_called(client, as_role, fake_db, monkeypatch):
    monkeypatch.delenv("COMPOSIO_API_KEY", raising=False)
    as_role("Admin", ADMIN)
    assert (await client.get("/connected-apps")).json()["available"] is False
    assert (await client.get("/connected-apps/accounts")).json()["accounts"] == []
    for method, path, body in (
        ("PUT", "/logs", {"logs": "kept"}), ("PUT", "/gmail", {"actions": [SEARCH]}), ("DELETE", "/gmail", None),
        ("POST", "/gmail/connect", None), ("POST", "/finish", {}), ("DELETE", "/gmail/connection", None),
    ):
        assert (await client.request(method, f"/connected-apps{path}", json=body)).status_code == 404
    with pytest.raises(ToolNotConfiguredError):
        await load_connected_app({"id": GMAIL}, user_id=ANN)
    await flow.remove_ended()
    assert fake_db.tables == {}


async def test_no_app_is_turned_on_before_somebody_said_who_keeps_the_logs(client, as_role, server, fake_db):
    as_role("Admin", ADMIN)
    response = await client.put("/connected-apps/gmail", json={"actions": [SEARCH]})
    assert response.status_code == 409 and "logs" in response.json()["detail"]
    assert server.calls == [] and fake_db.rows("tools") == []


@pytest.mark.parametrize("role", ["Builder", "Viewer"])
async def test_only_an_admin_turns_apps_on_and_off(client, as_role, gmail, role):
    as_role(role, ANN)
    for method, path, body in (
        ("GET", "", None), ("PUT", "/logs", {"logs": "kept"}), ("PUT", "/slack", {"actions": ["SLACK_SEND_MESSAGE"]}),
        ("DELETE", "/gmail", None),
    ):
        assert (await client.request(method, f"/connected-apps{path}", json=body)).status_code == 403


async def test_an_app_is_turned_on_with_its_rights_and_its_actions_can_change(client, as_role, gmail, fake_db):
    [made] = gmail.auth_configs.values()
    assert made["toolkit"] == {"slug": "gmail"} and made["auth_config"]["credentials"]["scopes"] == (
        "https://mail.google.com/,https://www.googleapis.com/auth/userinfo.email")  # Google blocks gmail.modify
    as_role("Admin", ADMIN)
    assert (await client.put("/connected-apps/gmail", json={"actions": [SEARCH]})).status_code == 204
    assert len(gmail.auth_configs) == 1 and list(await tools_of(ADMIN)) == [SEARCH.lower()]
    seen = (await client.get("/connected-apps")).json()
    app = next(app for app in seen["apps"] if app["toolkit"] == "gmail")
    assert app["enabled"] and app["connected_people"] == 1 and [a["slug"] for a in app["actions"] if a["chosen"]] == [SEARCH]
    assert seen["verifier_address"] == "https://chat.example/oauth/callback" and seen["checked"] and seen["logs"] == "kept"

    for actions in (["GMAIL_DELETE_EVERYTHING"], [SEARCH, "SLACK_SEND_MESSAGE"]):
        assert (await client.put("/connected-apps/gmail", json={"actions": actions})).status_code == 422
    assert (await client.put("/connected-apps/other", json={"actions": [SEARCH]})).status_code == 404


async def test_nobody_changes_the_tool_of_an_app_by_hand(client, as_role, gmail, fake_db):
    as_role("Admin", ADMIN)
    assert (await client.put(f"/tools/{GMAIL}", json={"name": "Mine", "auth_method": "none"})).status_code == 422
    assert (await client.delete(f"/tools/{GMAIL}")).status_code == 422
    body = {"name": "Mine", "description": "", "auth_method": "composio", "url": "https://x.example/mcp"}
    assert (await client.post("/tools", json=body)).status_code == 422
    assert [row["name"] for row in fake_db.rows("tools")] == ["Gmail"]


async def test_turning_an_app_off_ends_the_access_to_every_account(client, as_role, gmail, fake_db):
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    as_role("Admin", ADMIN)
    assert (await client.delete("/connected-apps/gmail")).status_code == 204
    assert fake_db.rows("tools") == [] and fake_db.rows("composio_connections") == []
    await flow.remove_ended()
    assert gmail.accounts == {} and fake_db.rows("composio_removals") == []


# -- Connecting an account --------------------------------------------------------------------------------------------


async def test_the_first_account_is_connected_by_an_admin(client, as_role, server):
    as_role("Admin", ADMIN)
    await client.put("/connected-apps/logs", json={"logs": "not_kept"})
    await client.put("/connected-apps/gmail", json={"actions": [SEARCH]})
    as_role("Viewer", ANN)
    assert (await client.get("/connected-apps/accounts")).json()["can_connect"] is False
    assert (await client.post("/connected-apps/gmail/connect")).status_code == 409
    await connect(client, as_role, server, ADMIN, "admin@example.com", role="Admin")
    await connect(client, as_role, server, ANN, "ann@example.com")


async def test_a_connected_account_is_shown_to_its_owner_only_and_its_id_to_nobody(client, as_role, gmail, fake_db, caplog):
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    said = (await client.get("/connected-apps/accounts")).text + (await client.get("/tools")).text
    assert json.loads((await client.get("/connected-apps/accounts")).text)["accounts"][0] | {"actions": []} == {
        "toolkit": "gmail", "name": "Gmail", "description": APPS["gmail"].description, "status": "active",
        "label": "ann@example.com", "actions": [],
    }
    as_role("Viewer", BOB)
    [account] = (await client.get("/connected-apps/accounts")).json()["accounts"]
    assert account["status"] == "none" and account["label"] == ""
    saved = connection(fake_db, ANN)["connected_account_id"]
    account_id = decrypt_value(saved)
    assert account_id.startswith("ca_") and account_id not in saved
    as_role("Admin", ADMIN)
    said += (await client.get("/connected-apps")).text + caplog.text
    assert account_id not in said and KEY not in said and next(iter(gmail.auth_configs)) not in said


async def test_a_link_that_was_passed_on_connects_nothing(client, as_role, gmail, fake_db):
    """Ann sends Bob her link, and Bob signs in with his own mailbox: Ann must not get it."""
    uri = gmail.sign_in(await begin(client, as_role, ANN), "bob@example.com")
    as_role("Viewer", BOB)
    response = await client.post("/connected-apps/finish", json={"session_uri": uri})
    assert response.status_code == 400 and connection(fake_db, ANN)["status"] == "pending"
    for who in (ANN, BOB):
        with pytest.raises(ToolNotConfiguredError):
            await tools_of(who)


async def test_a_sign_in_counts_once_and_only_for_an_account_that_was_begun_here(client, as_role, gmail, fake_db):
    uri = gmail.sign_in(await begin(client, as_role, ANN), "ann@example.com")
    assert (await client.post("/connected-apps/finish", json={"session_uri": uri})).status_code == 200
    assert (await client.post("/connected-apps/finish", json={"session_uri": uri})).status_code == 400

    gmail.accounts["ca_else"] = {"user_id": composio.person(ANN), "status": "INITIATED"}
    uri = gmail.sign_in("https://connect.example/link/ca_else", "else@example.com")
    assert (await client.post("/connected-apps/finish", json={"session_uri": uri})).status_code == 400
    await flow.remove_ended()
    assert "ca_else" not in gmail.accounts and connection(fake_db, ANN)["account_label"] == "ann@example.com"


async def test_a_return_without_a_check_connects_nothing(client, as_role, gmail):
    account_id = (await begin(client, as_role, ANN)).rsplit("/", 1)[1]
    gmail.accounts[account_id] |= {"status": "ACTIVE", "mail": "somebody@example.com"}  # what Composio does without the address
    response = await client.post("/connected-apps/finish", json={"failed": False})
    assert response.status_code == 409 and "Composio's settings" in response.json()["detail"]
    with pytest.raises(ToolNotConfiguredError):
        await tools_of(ANN)
    await flow.remove_ended()
    assert account_id not in gmail.accounts


async def test_a_cancelled_sign_in_connects_nothing_and_ends_no_other(client, as_role, gmail):
    address = await begin(client, as_role, ANN)
    response = await client.post("/connected-apps/finish", json={"failed": True})
    assert response.status_code == 409 and "not completed" in response.json()["detail"]
    with pytest.raises(ToolNotConfiguredError):
        await tools_of(ANN)
    uri = gmail.sign_in(address, "ann@example.com")
    assert (await client.post("/connected-apps/finish", json={"session_uri": uri})).status_code == 200


async def test_connecting_again_takes_the_place_of_what_was_not_finished_or_has_ended(client, as_role, gmail, fake_db):
    await begin(client, as_role, ANN)
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    assert (await client.post("/connected-apps/gmail/connect")).status_code == 409
    connection(fake_db, ANN)["status"] = "expired"
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    await flow.remove_ended()
    assert len(gmail.accounts) == 2  # the admin's and the last one


async def test_an_account_without_an_id_of_the_database_cannot_connect(client, as_role, gmail):
    as_role("Viewer", "dev-local-user")
    assert (await client.post("/connected-apps/gmail/connect")).status_code == 400
    assert (await client.get("/connected-apps/accounts")).json()["can_connect"] is False


async def test_what_composio_says_is_for_the_log(client, as_role, gmail, monkeypatch):
    monkeypatch.setenv("COMPOSIO_API_KEY", "ak_wrong")
    as_role("Viewer", ANN)
    response = await client.post("/connected-apps/gmail/connect")
    assert response.status_code == 502 and "admin" in response.json()["detail"] and "Invalid API key" not in response.text


# -- Ending the access -------------------------------------------------------------------------------------------------


async def test_disconnecting_ends_only_the_own_access_and_first_at_the_app(client, as_role, gmail, fake_db):
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    await connect(client, as_role, gmail, BOB, "bob@example.com")
    as_role("Viewer", ANN)
    account_id = decrypt_value(connection(fake_db, ANN)["connected_account_id"])
    assert (await client.delete("/connected-apps/gmail/connection")).status_code == 204
    with pytest.raises(ToolNotConfiguredError):
        await tools_of(ANN)
    assert "bob@example.com" in await use(BOB)
    gmail.calls.clear()
    await flow.remove_ended()
    assert gmail.calls == [("POST", f"/connected_accounts/{account_id}/revoke"), ("DELETE", f"/connected_accounts/{account_id}")]


async def test_a_removal_is_tried_until_it_works(client, as_role, gmail, fake_db):
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    gmail.fails = {"revoke": 503}
    await client.delete("/connected-apps/gmail/connection")
    await flow.remove_ended()
    [removal] = fake_db.rows("composio_removals")
    assert removal["attempts"] == 1 and removal["next_try_at"] > datetime.now(UTC).isoformat()
    gmail.calls.clear()
    await flow.remove_ended()
    assert gmail.calls == []  # not yet
    removal["next_try_at"] = datetime.now(UTC).isoformat()
    gmail.fails = {}
    await flow.remove_ended()
    assert fake_db.rows("composio_removals") == [] and len(gmail.accounts) == 1


async def test_an_account_that_cannot_be_revoked_is_deleted_all_the_same(client, as_role, gmail, fake_db):
    await begin(client, as_role, ANN)
    await client.delete("/connected-apps/gmail/connection")
    gmail.fails = {"revoke": 400}
    await flow.remove_ended()
    assert len(gmail.accounts) == 1 and fake_db.rows("composio_removals") == []


async def test_the_repairs_end_what_nobody_finished(client, as_role, gmail, fake_db, monkeypatch):
    await begin(client, as_role, ANN)
    await scheduler_loop.repair_cycle()
    assert len(gmail.accounts) == 2
    connection(fake_db, ANN)["created_at"] = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    await scheduler_loop.repair_cycle()
    assert len(gmail.accounts) == 1


# -- Using it -----------------------------------------------------------------------------------------------------------


async def test_each_person_works_with_their_own_account(client, as_role, gmail):
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    await connect(client, as_role, gmail, BOB, "bob@example.com")
    assert json.loads(await use(ANN)) == {"mailbox": "ann@example.com"}
    assert json.loads(await use(BOB)) == {"mailbox": "bob@example.com"}
    for nobody in ("", "dev-local-user", "00000000-0000-0000-0000-00000000c001"):
        with pytest.raises(ToolNotConfiguredError):
            await tools_of(nobody)


async def test_the_model_cannot_choose_whose_account_or_file(client, as_role, gmail):
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    before = len(gmail.executed)
    said = await use(ANN, SEND, **MAIL, user_id="bob@example.com", attachment="/etc/passwd")
    assert "attachment, user_id" in said and "Nothing was done" in said and len(gmail.executed) == before


async def test_a_disconnected_account_ends_at_once_for_an_agent_that_holds_its_tools(client, as_role, gmail):
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    tools = await tools_of(ANN)
    await client.delete("/connected-apps/gmail/connection")
    said = await tools[SEND.lower()].ainvoke(MAIL)
    assert "Nothing was done" in said and "Connect your account for Gmail" in said and gmail.executed == []


async def test_an_action_that_was_turned_off_ends_at_once(client, as_role, gmail):
    tools = await tools_of(ADMIN)
    as_role("Admin", ADMIN)
    await client.put("/connected-apps/gmail", json={"actions": [SEARCH]})
    assert "turned off" in await tools[SEND.lower()].ainvoke(MAIL) and gmail.executed == []


async def test_access_that_ended_at_the_app_asks_to_connect_again(client, as_role, gmail, fake_db):
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    gmail.accounts[decrypt_value(connection(fake_db, ANN)["connected_account_id"])]["status"] = "EXPIRED"
    said = await use(ANN)
    assert "has ended" in said and "ca_" not in said
    [account] = (await client.get("/connected-apps/accounts")).json()["accounts"]
    assert account["status"] == "expired"


async def test_a_write_without_an_answer_is_never_repeated(gmail):
    gmail.answers = [(504, "gateway timeout")]
    said = await use(ADMIN, SEND, **MAIL)
    assert len(gmail.executed) == 1 and "may" in said and "Nothing was done" not in said


async def test_only_reading_is_tried_again_when_there_were_too_many(gmail, monkeypatch):
    monkeypatch.setattr("app.features.tools.loaders.composio._WAITS", (0, 0))
    gmail.answers = [(429, "slow down"), (429, "slow down")]
    assert "admin@example.com" in await use(ADMIN) and len(gmail.executed) == 3
    gmail.answers = [(429, "slow down")]
    assert "too many" in await use(ADMIN, SEND, **MAIL) and len(gmail.executed) == 4


async def test_no_credit_is_for_an_admin(gmail, caplog):
    gmail.answers = [(402, "Insufficient credits")]
    said = await use(ADMIN)
    assert "admin" in said and "credits" not in said and "Insufficient credits" in caplog.text


async def test_what_the_app_refused_is_told_without_the_id_of_the_account(gmail):
    gmail.answers = [(200, {"data": {}, "successful": False, "error": "ca_12-x has no such label", "log_id": "log_9"})]
    said = await use(ADMIN)
    assert "no such label" in said and "ca_12" not in said


async def test_each_action_is_written_down_without_its_content(gmail, monkeypatch):
    kept = []
    monkeypatch.setattr("app.features.governance.audit_logger._persist_jsonl", kept.append)
    await use(ADMIN, SEND, **MAIL)
    [entry] = kept
    text = json.dumps(entry, default=str)
    assert all(part in text for part in (ADMIN, SEND, "gmail", "log_1", "success"))
    assert not any(value in text for value in MAIL.values()) and "ca_" not in text


# -- The list of apps ----------------------------------------------------------------------------------------------------


def test_every_action_has_a_definition_and_is_known_by_what_it_does():
    for app in APPS.values():
        assert {action.slug for action in app.actions} == set(definitions(app.toolkit))
        for action in app.actions:
            assert action.kind in (READS, WRITES, ALWAYS) and changes_outside(action.name) == (action.kind != READS), action
            schema = definitions(app.toolkit)[action.slug]["input_schema"]
            assert not {"user_id", "from_email", "attachment"} & set(schema["properties"]), action
    names = [action.name for app in APPS.values() for action in app.actions]
    assert len(names) == len(set(names))


async def test_the_tool_row_holds_no_secret(gmail):
    row = await tool_dal.get_tool(GMAIL)
    assert row["api_key"] == "" and KEY not in json.dumps(row, default=str)
