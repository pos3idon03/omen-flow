"""An admin adds an app of Composio's list that nobody has checked. What its actions do is taken from Composio, once."""

import importlib
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from postgrest.exceptions import APIError

from app.dal import connected_apps_dal, tool_dal
from app.features.tools.connected_apps import added, flow
from app.features.tools.connected_apps.catalogue import APPS, added_tool_id, is_connected_app
from app.features.tools.loaders.composio import approval_marks, load_connected_app
from app.features.workflow import workflow_executor, workflow_manager
from app.utils.errors import ToolNotConfiguredError
from app.utils.tool_outcome import changes_outside
from tests.features.tools.composio_server import CLIENT_SECRET, CREATE_PAGE, FILE, READ_PAGE, SEARCH_PAGES, action, toolkit
from tests.features.tools.connected_gmail import ADMIN, ANN, NOTION, connect, notion, server  # noqa: F401  fixtures

ALL = [READ_PAGE, SEARCH_PAGES, CREATE_PAGE]


@pytest.fixture
async def admin(server, client, as_role):  # noqa: F811
    """What an admin asks for, once they have said who keeps the logs."""
    as_role("Admin", ADMIN)
    await client.put("/connected-apps/logs", json={"logs": "kept"})

    async def ask(method: str, path: str, status: int = 200, **body):
        response = await client.request(method, f"/connected-apps{path}", json=body or None)
        assert response.status_code == status, response.text
        return response.json() if response.content else None

    return ask


async def tools_of(who: str) -> dict:
    return {tool.name: tool for tool in await load_connected_app({"id": NOTION}, user_id=who)}


def slugs_of(server) -> set[str]:  # noqa: F811
    return {made["toolkit"]["slug"] for made in server.auth_configs.values()}


# -- Which tool is a connected app -----------------------------------------------------------------------------------


def test_the_id_of_an_app_says_that_it_is_one():
    assert added_tool_id("notion") == "6f0f2a3e-c0a9-8a1d-" + added_tool_id("notion")[19:]  # saved workflows hold it
    assert added_tool_id("notion") != added_tool_id("salesforce")
    for app in (*(app.tool_id for app in APPS.values()), NOTION, NOTION.upper(), NOTION.replace("-", "")):
        assert is_connected_app(app), app
    for other in ("", None, "t-1", "00000000-0000-0000-0000-00000000ad01", "6f0f2a3e-5d0b-4f0e-9d1c-2b1f7a4c9e10"):
        assert not is_connected_app(other), other


# -- What an admin can add ---------------------------------------------------------------------------------------------


async def test_only_apps_with_a_sign_in_of_composio_can_be_added(admin, server):  # noqa: F811
    [notion_, salesforce] = (await admin("GET", "/available"))["apps"]
    assert notion_ == {"toolkit": "notion", "name": "Notion", "description": "Notion keeps what a team writes.", "actions_count": 6}
    assert salesforce["toolkit"] == "salesforce"
    assert [app["toolkit"] for app in (await admin("GET", "/available?search=SALES"))["apps"]] == ["salesforce"]
    assert len([path for _, path in server.calls if path == "/toolkits"]) == 1  # not asked again for each letter
    await admin("GET", f"/available?search={'x' * 101}", 422)
    for toolkit_ in ("odoo", "clock", "nowhere", "NOTION"):
        await admin("GET", f"/{toolkit_}/actions", 404)
        await admin("PUT", f"/{toolkit_}", 404, actions=[READ_PAGE])
    assert server.auth_configs == {}


async def test_a_long_list_is_cut_and_read_again_after_a_while(admin, server, monkeypatch):  # noqa: F811
    server.toolkits = [toolkit(f"app{n}", f"App {n}") for n in range(60)]
    assert len((await admin("GET", "/available"))["apps"]) == 50
    server.toolkits = [toolkit("newer", "Newer")]
    when = time.monotonic() + 601
    monkeypatch.setattr(added, "time", SimpleNamespace(monotonic=lambda: when))
    assert [app["toolkit"] for app in (await admin("GET", "/available"))["apps"]] == ["newer"]


async def test_the_kind_is_what_composio_says_and_in_doubt_it_asks(admin):
    seen = await admin("GET", "/notion/actions")
    assert {a["slug"]: (a["kind"], a["chosen"]) for a in seen["actions"]} == {  # none that needs a file or is deprecated
        READ_PAGE: ("reads", True), SEARCH_PAGES: ("always_asks", False), CREATE_PAGE: ("always_asks", False),
        "NOTION_READ_AND_MARK": ("always_asks", False),
    }
    assert seen["version"] == "20261220_00" and seen["scopes"] == [] and "input_schema" not in seen["actions"][0]
    assert (await admin("GET", "/salesforce/actions"))["scopes"] == ["api", "refresh_token"]


@pytest.mark.parametrize("name, kind", [
    ("SEND_PAGE", "always_asks"), ("POST", "always_asks"), ("WATCH_PAGE", "always_asks"),
    ("LIST_POST_COMMENTS", "reads"), ("WHO_AM_I", "reads"), ("SENDER_LIST", "reads"),
])
async def test_a_name_that_begins_with_a_changing_word_asks_whatever_the_hint_says(admin, server, name, kind):  # noqa: F811
    server.tools["notion"] = [action(f"NOTION_{name}", "readOnlyHint")]
    [seen] = (await admin("GET", "/notion/actions"))["actions"]
    assert seen["kind"] == kind


async def test_every_page_of_the_actions_is_read(admin, server):  # noqa: F811
    server.page_size = 2
    server.tools["notion"] = [action(f"NOTION_READ_{n}", "readOnlyHint") for n in range(5)]
    assert len((await admin("GET", "/notion/actions"))["actions"]) == 5
    await admin("PUT", "/notion", 204, actions=["NOTION_READ_4"])


async def test_a_list_without_an_end_is_given_up(admin, server):  # noqa: F811
    server.page_size = 1
    server.tools["notion"] = [action(f"NOTION_READ_{n}", "readOnlyHint") for n in range(20)]
    assert len((await admin("GET", "/notion/actions"))["actions"]) == 10


async def test_at_most_twelve_actions_are_proposed_and_long_texts_are_cut(admin, server):  # noqa: F811
    server.tools["notion"] = [action(f"NOTION_READ_{n}", "important", "readOnlyHint") for n in range(20)]
    server.tools["notion"][0] |= {"name": "a\n" * 200, "description": "d" * 5000}
    [first, *others] = (await admin("GET", "/notion/actions"))["actions"]
    assert sum(a["chosen"] for a in [first, *others]) == 12
    assert len(first["description"]) == 1500 and len(first["label"]) == 100 and "\n" not in first["label"]


async def test_the_browser_does_not_say_what_an_action_does(admin, fake_db):
    await admin("PUT", "/notion", 204, actions=[CREATE_PAGE], kind="reads", kinds={CREATE_PAGE: "reads"})
    [stored] = fake_db.rows("composio_added_apps")
    assert [(a["slug"], a["kind"]) for a in stored["actions"]] == [(CREATE_PAGE, "always_asks")]
    await admin("PUT", "/notion", 422, actions=[{"slug": CREATE_PAGE, "kind": "reads"}])


@pytest.mark.parametrize("actions", [
    ["GMAIL_SEND_EMAIL"], [READ_PAGE, "../execute/X"], ["NOTION_ATTACH"], ["NOTION_READ_OLD_PAGE"], [f"NOTION_{n}" for n in range(31)],
], ids=["of another app", "no name", "needs a file", "deprecated", "too many"])
async def test_what_is_no_action_for_agents_is_refused_and_nothing_is_left(admin, server, fake_db, actions):  # noqa: F811
    refused = await admin("PUT", "/notion", 422, actions=actions)
    assert isinstance(refused["detail"], str)
    assert server.auth_configs == {} and not fake_db.rows("tools") and not fake_db.rows("composio_added_apps")


async def test_thirty_actions_can_be_chosen(admin, server):  # noqa: F811
    server.tools["notion"] = [action(f"NOTION_READ_{n}", "readOnlyHint") for n in range(31)]
    await admin("PUT", "/notion", 422, actions=[f"NOTION_READ_{n}" for n in range(31)])
    await admin("PUT", "/notion", 204, actions=[f"NOTION_READ_{n}" for n in range(30)])


async def test_definitions_that_are_too_large_are_refused(admin, server, fake_db):  # noqa: F811
    server.tools["notion"] = [action(READ_PAGE, "readOnlyHint", page={"description": "x" * 300_000})]
    assert "fewer actions" in (await admin("PUT", "/notion", 422, actions=[READ_PAGE]))["detail"]
    assert server.auth_configs == {} and not fake_db.rows("tools")


async def test_the_checked_apps_are_not_added(admin):
    assert "gmail" not in {app["toolkit"] for app in (await admin("GET", "/available"))["apps"]}
    assert "list" in (await admin("GET", "/gmail/actions", 409))["detail"]


async def test_an_added_app_is_in_the_list_and_can_be_changed_and_turned_off(admin, server, fake_db):  # noqa: F811
    await admin("PUT", "/notion", 204, actions=[READ_PAGE, CREATE_PAGE])
    apps = {app["toolkit"]: app for app in (await admin("GET", ""))["apps"]}
    assert set(apps) == {*APPS, "notion"} and not apps["gmail"]["added"] and not apps["gmail"]["enabled"]
    assert apps["notion"]["added"] and apps["notion"]["enabled"]
    assert [(a["label"], a["kind"], a["chosen"]) for a in apps["notion"]["actions"]] == [
        ("Read page", "reads", True), ("Create page", "always_asks", True)]
    assert "notion" not in {app["toolkit"] for app in (await admin("GET", "/available"))["apps"]}

    await admin("PUT", "/notion", 204, actions=[CREATE_PAGE])
    assert len(server.auth_configs) == 1
    assert [a["slug"] for a in (await admin("GET", "/notion/actions"))["actions"] if a["chosen"]] == [CREATE_PAGE]

    await admin("DELETE", "/notion", 204)
    assert fake_db.rows("tools") == [] and fake_db.rows("composio_added_apps") == []
    assert set(APPS) == {app["toolkit"] for app in (await admin("GET", ""))["apps"]}
    await admin("PUT", "/notion", 204, actions=[READ_PAGE])
    assert [row["id"] for row in fake_db.rows("tools")] == [NOTION]  # workflows find it again


async def test_saving_again_reads_the_newest_version_and_names_what_is_gone(admin, server, fake_db):  # noqa: F811
    await admin("PUT", "/notion", 204, actions=[READ_PAGE, CREATE_PAGE])
    [before] = [dict(row) for row in fake_db.rows("composio_added_apps")]
    server.tools["notion"] = [one | {"version": "20270101_00"} for one in server.tools["notion"] if one["slug"] != CREATE_PAGE]
    refused = await admin("PUT", "/notion", 422, actions=[READ_PAGE, CREATE_PAGE])
    assert CREATE_PAGE in refused["detail"] and READ_PAGE not in refused["detail"]
    assert fake_db.rows("composio_added_apps") == [before]
    # The page finds what is gone by comparing these two.
    assert CREATE_PAGE not in {a["slug"] for a in (await admin("GET", "/notion/actions"))["actions"]}
    shown = next(app for app in (await admin("GET", ""))["apps"] if app["toolkit"] == "notion")
    assert [a["slug"] for a in shown["actions"]] == [READ_PAGE, CREATE_PAGE]
    await admin("PUT", "/notion", 204, actions=[READ_PAGE])
    [after] = fake_db.rows("composio_added_apps")
    assert after["version"] == "20270101_00" and after["updated_at"] > before["updated_at"]


async def test_a_checked_app_works_through_the_new_ways_too(admin, server):  # noqa: F811
    await admin("GET", "/gmail/scopes", 404)
    await admin("PUT", "/gmail/scopes", 404, scopes=["a"])
    await admin("PUT", "/gmail", 422, actions=["GMAIL_FETCH_EMAILS"], scopes=[])
    await admin("PUT", "/gmail", 204, actions=["GMAIL_FETCH_EMAILS"], scopes=["one", "two", "one"])
    assert await admin("GET", "/gmail/scopes") == {"scopes": ["one", "two"]}
    await admin("PUT", "/gmail", 204, actions=["GMAIL_FETCH_EMAILS"])
    assert await admin("GET", "/gmail/scopes") == {"scopes": ["one", "two"]}
    await admin("PUT", "/gmail", 204, actions=["GMAIL_FETCH_EMAILS"], scopes=["three"])
    await admin("PUT", "/gmail/scopes", 422, scopes=[])
    assert await admin("GET", "/gmail/scopes") == {"scopes": ["three"]}


# -- Rights ------------------------------------------------------------------------------------------------------------


async def test_a_new_app_asks_for_the_usual_rights_or_those_of_the_admin(admin):
    await admin("PUT", "/salesforce", 422, actions=["SALESFORCE_LIST_ACCOUNTS"], scopes=[])
    await admin("PUT", "/salesforce", 204, actions=["SALESFORCE_LIST_ACCOUNTS"])
    assert (await admin("GET", "/salesforce/scopes"))["scopes"] == ["api", "refresh_token"]
    await admin("PUT", "/salesforce", 204, actions=["SALESFORCE_LIST_ACCOUNTS"], scopes=["api"])
    await admin("PUT", "/salesforce", 204, actions=["SALESFORCE_LIST_ACCOUNTS"])
    await admin("PUT", "/salesforce", 204, actions=["SALESFORCE_LIST_ACCOUNTS"], scopes=None)
    for path, more in (("/salesforce", {"actions": ["SALESFORCE_LIST_ACCOUNTS"]}), ("/salesforce/scopes", {})):
        assert "at least one right" in (await admin("PUT", path, 422, scopes=[], **more))["detail"]
    assert (await admin("GET", "/salesforce/actions"))["scopes"] == ["api"]
    await admin("PUT", "/notion", 204, actions=[READ_PAGE], scopes=[])  # it has no rights to ask for
    await admin("PUT", "/notion/scopes", 204, scopes=[])


@pytest.mark.parametrize("scopes", [["a b"], ["a,b"], [""], ["a\n"], ["x" * 301], [f"s{n}" for n in range(61)]])
async def test_rights_that_would_be_read_as_others_are_refused(admin, server, scopes):  # noqa: F811
    await admin("PUT", "/notion", 422, actions=[READ_PAGE], scopes=scopes)
    assert server.auth_configs == {}
    await admin("PUT", "/notion", 204, actions=[READ_PAGE])
    assert isinstance((await admin("PUT", "/notion/scopes", 422, scopes=scopes))["detail"], str)
    assert (await admin("GET", "/notion/scopes"))["scopes"] == []


async def test_no_secret_and_no_id_of_composio_is_shown_or_logged(admin, server, client, as_role, caplog):  # noqa: F811
    caplog.set_level("DEBUG")
    await admin("PUT", "/notion", 204, actions=ALL)
    said = [await admin("GET", path) for path in ("", "/available", "/notion/actions", "/notion/scopes")]
    server.fails = {"auth_configs": 500}
    said.append(await admin("GET", "/notion/scopes", 502))
    said.append((await client.get("/tools")).json())
    ours = "".join(r.getMessage() for r in caplog.records if r.name.startswith("app"))
    text = json.dumps(said) + ours
    assert CLIENT_SECRET not in text + caplog.text and next(iter(server.auth_configs)) not in text


# -- When something fails half way ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("what", ["toolkits", "tools", "auth_configs"])
async def test_composio_away_while_adding_leaves_nothing_behind(admin, server, fake_db, what):  # noqa: F811
    server.fails = {what: 503}
    assert "try again" in (await admin("PUT", "/notion", 502, actions=[READ_PAGE]))["detail"]
    assert server.auth_configs == {} and not fake_db.rows("tools") and not fake_db.rows("composio_added_apps")


def broken(*_, **__):
    raise APIError({"message": "no", "code": "57014", "hint": None, "details": None})


def cut_off(*_, **__):
    raise httpx.ReadError("the connection was lost")


@pytest.mark.parametrize("module, name", [(tool_dal, "create_tool"), (connected_apps_dal, "save_added_app")])
async def test_an_app_that_is_not_saved_leaves_nothing_at_composio_either(admin, server, fake_db, monkeypatch, module, name):  # noqa: F811
    monkeypatch.setattr(module, name, broken)
    await admin("PUT", "/notion", 409, actions=[READ_PAGE])
    assert ("DELETE", "/auth_configs/ac_1") in server.calls and server.auth_configs == {}
    assert not fake_db.rows("tools") and not fake_db.rows("composio_added_apps")


async def test_an_app_is_removed_also_when_the_answer_of_the_database_was_lost(admin, server, fake_db, monkeypatch, caplog):  # noqa: F811
    create = tool_dal.create_tool

    async def lost(data):
        await create(data)
        cut_off()

    monkeypatch.setattr(tool_dal, "create_tool", lost)
    await admin("PUT", "/notion", 409, actions=[READ_PAGE])
    assert server.auth_configs == {} and fake_db.rows("tools") == [] and "ReadError" in caplog.text
    monkeypatch.setattr(tool_dal, "delete_app", cut_off)
    await admin("PUT", "/notion", 409, actions=[READ_PAGE])


async def test_the_log_says_why_an_app_was_not_saved(admin, monkeypatch, caplog):
    monkeypatch.setattr(tool_dal, "create_tool", broken)
    await admin("PUT", "/notion", 409, actions=[READ_PAGE])
    assert "57014" in caplog.text


@pytest.mark.parametrize("app, slug", [("gmail", "GMAIL_FETCH_EMAILS"), ("salesforce", "SALESFORCE_LIST_ACCOUNTS")])
@pytest.mark.parametrize("fault", [broken, cut_off])
async def test_the_rights_stay_when_the_database_fails(admin, monkeypatch, app, slug, fault):
    await admin("PUT", f"/{app}", 204, actions=[slug], scopes=["old"])
    with monkeypatch.context() as patch:
        patch.setattr(tool_dal, "update_tool", fault)
        assert "not saved" in (await admin("PUT", f"/{app}", 409, actions=[slug], scopes=["new"]))["detail"]
    assert await admin("GET", f"/{app}/scopes") == {"scopes": ["old"]}


@pytest.mark.parametrize("app, first, then", [
    ("gmail", "GMAIL_FETCH_EMAILS", "GMAIL_LIST_LABELS"), ("notion", READ_PAGE, CREATE_PAGE),
])
async def test_when_only_the_rights_fail_the_admin_reads_that_the_actions_are_saved(admin, server, fake_db, app, first, then):  # noqa: F811
    await admin("PUT", f"/{app}", 204, actions=[first])
    server.fails = {"auth_configs": 500}
    said = (await admin("PUT", f"/{app}", 502, actions=[then], scopes=["new"]))["detail"]
    assert "actions" in said and "are saved, but its rights are not" in said
    assert fake_db.rows("tools")[0]["composio_actions"] == [then]


@pytest.mark.parametrize("app, slug, again", [("gmail", "GMAIL_FETCH_EMAILS", "turn it on again"), ("notion", READ_PAGE, "add it again")])
async def test_sign_in_settings_that_are_gone_at_composio_are_told(admin, server, app, slug, again):  # noqa: F811
    await admin("PUT", f"/{app}", 204, actions=[slug])
    server.auth_configs.clear()
    asked = [await admin("GET", f"/{app}/scopes", 409), await admin("PUT", f"/{app}/scopes", 409, scopes=["a"])]
    asked.append(await admin("PUT", f"/{app}", 409, actions=[slug], scopes=["a"]))
    if app == "notion":
        asked.append(await admin("GET", "/notion/actions", 409))
    assert all("are gone at Composio" in one["detail"] and one["detail"].endswith(f"Turn it off and {again}.") for one in asked)
    said = (await admin("POST", f"/{app}/connect", 409))["detail"]  # a person who connects is told who can do it
    assert "are gone at Composio" in said and said.endswith(f"An admin must turn it off and {again}.")
    await admin("DELETE", f"/{app}", 204)
    await admin("PUT", f"/{app}", 204, actions=[slug])
    assert (await admin("POST", f"/{app}/connect", 200))["authorization_url"]


async def test_who_was_slower_does_not_remove_the_app_of_the_other(admin, server, fake_db, monkeypatch):  # noqa: F811
    await admin("PUT", "/notion", 204, actions=[READ_PAGE])

    async def not_there_yet(_):
        return None

    monkeypatch.setattr(tool_dal, "get_tool", not_there_yet)
    monkeypatch.setattr(tool_dal, "create_tool", broken)
    await admin("PUT", "/notion", 409, actions=[CREATE_PAGE])
    assert len(server.auth_configs) == 1 and len(fake_db.rows("tools")) == len(fake_db.rows("composio_added_apps")) == 1


@pytest.mark.parametrize("module, name", [(connected_apps_dal, "save_added_app"), (tool_dal, "update_tool")])
async def test_between_the_two_steps_of_saving_no_action_runs_that_is_not_stored_and_chosen(
    notion, client, as_role, monkeypatch, module, name,  # noqa: F811
):
    """Two rows are saved, one after the other. READ stays, SEARCH and CREATE go, MARK is new."""
    as_role("Admin", ADMIN)
    with monkeypatch.context() as patch:
        patch.setattr(module, name, broken)
        body = {"actions": [READ_PAGE, "NOTION_READ_AND_MARK"]}
        assert (await client.put("/connected-apps/notion", json=body)).status_code == 409
    before = {"notion_read_page", "notion_search_pages_execute", "notion_create_page"}
    assert set(await tools_of(ADMIN)) == (before if name == "save_added_app" else {"notion_read_page"})


async def test_a_row_without_its_actions_has_none_and_can_be_turned_off(notion, client, as_role, fake_db):  # noqa: F811
    fake_db.rows("composio_added_apps").clear()
    assert await tools_of(ADMIN) == {}
    as_role("Admin", ADMIN)
    assert next(a for a in (await client.get("/connected-apps")).json()["apps"] if a["added"])["actions"] == []
    assert (await client.delete("/connected-apps/notion")).status_code == 204


# -- Using it ------------------------------------------------------------------------------------------------------------


async def test_agents_load_it_without_composio_and_use_the_stored_version(notion):  # noqa: F811
    notion.calls.clear()
    notion.fails = {"tools": 503, "toolkits": 503}
    tools = await tools_of(ADMIN)
    assert notion.calls == [] and set(tools) == {"notion_read_page", "notion_search_pages_execute", "notion_create_page"}
    said = await tools["notion_create_page"].ainvoke({"title": "x"})
    assert "gave no answer" in said and "not known whether" in said
    notion.fails = {}
    assert "admin@example.com" in await tools["notion_read_page"].ainvoke({"page": "p"})
    assert notion.executed[-1]["version"] == "20261220_00" and notion.executed[-1]["slug"] == READ_PAGE


async def test_each_person_has_an_account_of_their_own_there(notion, client, as_role):  # noqa: F811
    with pytest.raises(ToolNotConfiguredError, match="Connect your account for Notion"):
        await tools_of(ANN)
    await connect(client, as_role, notion, ANN, "ann@example.com", app="notion")
    assert "ann@example.com" in await (await tools_of(ANN))["notion_read_page"].ainvoke({"page": "p"})
    [account] = (await client.get("/connected-apps/accounts")).json()["accounts"]
    assert (account["name"], account["status"], account["actions"]) == (
        "Notion", "active", ["Read page", "Search pages", "Create page"])
    assert (await client.delete("/connected-apps/notion/connection")).status_code == 204
    with pytest.raises(ToolNotConfiguredError):
        await tools_of(ANN)


async def test_turning_it_off_ends_the_access_to_every_account(notion, client, as_role, fake_db):  # noqa: F811
    tools = await tools_of(ADMIN)
    as_role("Admin", ADMIN)
    await client.delete("/connected-apps/notion")
    assert "Nothing was done" in await tools["notion_read_page"].ainvoke({"page": "p"}) and notion.executed == []
    await flow.remove_ended()
    assert notion.accounts == {}


async def test_an_argument_that_agents_do_not_have_is_refused(notion):  # noqa: F811
    tools = await tools_of(ADMIN)
    assert set(tools["notion_create_page"].args_schema["properties"]) == {"title"}
    assert set(tools["notion_read_page"].args_schema["properties"]) == {"page"}
    for more in ({"cover": "/etc/passwd"}, {"user_id": "bob"}):
        assert "Nothing was done" in await tools["notion_create_page"].ainvoke({"title": "x", **more})
    assert notion.executed == []


async def test_an_action_that_became_another_kind_does_not_run_in_an_agent_that_holds_it(notion, client, as_role):  # noqa: F811
    tools = await tools_of(ADMIN)
    notion.tools["notion"][0]["tags"] = ["updateHint"]
    as_role("Admin", ADMIN)
    await client.put("/connected-apps/notion", json={"actions": ALL})
    said = await tools["notion_read_page"].ainvoke({"page": "p"})
    assert "has just changed" in said and "Nothing was done" in said and notion.executed == []


async def test_actions_that_were_read_again_make_a_workflow_new(notion, client, as_role, monkeypatch):  # noqa: F811
    """Else a compiled workflow would keep the old ones, and a schedule would go on with what nobody has looked at."""
    async def manifest(_):
        return {"id": "w", "nodes": [{"id": "n", "config": {"skills": [NOTION]}}], "edges": []}

    monkeypatch.setattr(workflow_manager, "get_manifest", manifest)
    before = await workflow_executor.workflow_fingerprint("w")
    assert before == await workflow_executor.workflow_fingerprint("w") and before[1] is True
    as_role("Admin", ADMIN)
    await client.put("/connected-apps/notion", json={"actions": ALL})
    assert (await workflow_executor.workflow_fingerprint("w"))[0] != before[0]


async def test_each_action_is_written_down_without_its_content(notion, monkeypatch):  # noqa: F811
    kept = []
    monkeypatch.setattr("app.features.governance.audit_logger._persist_jsonl", kept.append)
    await (await tools_of(ADMIN))["notion_create_page"].ainvoke({"title": "the salary"})
    text = json.dumps(kept)
    assert len(kept) == 1 and CREATE_PAGE in text and ADMIN in text and "salary" not in text


async def test_every_name_fits_a_model_and_none_that_may_change_something_looks_like_reading(admin, server):  # noqa: F811
    server.tools["notion"] = [
        action(f"NOTION_GET_{'X' * 100}_{n}", *tags) for n, tags in enumerate((["readOnlyHint"], ["readOnlyHint"], [], []))
    ]
    await admin("PUT", "/notion", 204, actions=[one["slug"] for one in server.tools["notion"]])
    app = await added.app_of_row(await tool_dal.get_tool(NOTION))
    assert len({one.name for one in app.actions}) == 4 and all(len(one.name) <= 64 for one in app.actions)
    assert [changes_outside(one.name) for one in app.actions] == [False, False, True, True]


def test_of_two_tools_with_one_name_the_stricter_one_counts():
    changes, reads = (SimpleNamespace(name="x", metadata={"connected_app": kind}) for kind in ("always_asks", "reads"))
    for tools in ([changes, reads], [reads, changes]):
        assert approval_marks(tools) == {"asks_first": ["x"], "always_asks": ["x"], "only_reads": []}


@pytest.mark.parametrize("turned", [False, True])
async def test_no_two_actions_have_one_name_whatever_their_order(admin, server, turned):  # noqa: F811
    slugs = ["NOTION_QUERY", "NOTION_QUERY_EXECUTE"]
    server.tools["notion"] = [action(slugs[0]), action(slugs[1], "readOnlyHint")]
    await admin("PUT", "/notion", 204, actions=slugs[::-1] if turned else slugs)
    names = {one.slug: one.name for one in (await added.app_of_row(await tool_dal.get_tool(NOTION))).actions}
    assert names["NOTION_QUERY_EXECUTE"] == "notion_query_execute"
    assert names["NOTION_QUERY"] == "notion_query_aa500c33_execute"


async def test_lists_for_people_need_no_definitions_and_agents_never_use_the_list(notion, client, as_role, fake_db):  # noqa: F811
    [saved] = fake_db.rows("composio_added_apps")
    actions, saved["actions"] = saved["actions"], []
    as_role("Admin", ADMIN)
    shown = next(app for app in (await client.get("/connected-apps")).json()["apps"] if app["added"])
    assert [(a["label"], a["kind"]) for a in shown["actions"]] == [
        ("Read page", "reads"), ("Search pages", "always_asks"), ("Create page", "always_asks")]
    [account] = (await client.get("/connected-apps/accounts")).json()["accounts"]
    assert account["actions"] == ["Read page", "Search pages", "Create page"]
    assert await tools_of(ADMIN) == {}
    saved["actions"] = actions
    saved["listed"] = [{**one, "kind": "reads"} for one in saved["listed"]]
    assert approval_marks(list((await tools_of(ADMIN)).values()))["always_asks"] == ["notion_search_pages_execute", "notion_create_page"]


# -- The arguments of an action -----------------------------------------------------------------------------------------


def test_a_file_is_found_wherever_the_schema_names_it():
    defs = {"Outer": {"properties": {"in": {"$ref": "#/$defs/Inner"}}}, "Inner": FILE, "Loop": {"$ref": "#/$defs/Loop"}}
    schema = {"properties": {"a": {"$ref": "#/$defs/Outer"}, "b": {"$ref": "#/$defs/Loop"}, "c": {"title": "C"}}, "$defs": defs}
    made = added.arguments(schema)
    assert set(made["properties"]) == {"b", "c"} and made["properties"]["c"] == {}
    with pytest.raises(ValueError, match="needs"):
        added.arguments({**schema, "required": ["a"]})
    with pytest.raises(ValueError, match="has no"):
        added.arguments(schema, only=("z",))


@pytest.mark.parametrize("name", ["config", "run_manager", "self"])
async def test_an_argument_that_would_never_reach_the_app_is_not_offered(admin, server, name):  # noqa: F811
    server.tools["notion"] = [
        action("NOTION_READ_ONE", "readOnlyHint", page={}, **{"required": (name,)}), action("NOTION_READ_TWO", "readOnlyHint", page={}),
    ]
    for one in server.tools["notion"]:
        one["input_parameters"]["properties"][name] = {"type": "string"}
    assert [a["slug"] for a in (await admin("GET", "/notion/actions"))["actions"]] == ["NOTION_READ_TWO"]
    await admin("PUT", "/notion", 204, actions=["NOTION_READ_TWO"])
    [offered] = (await added.app_of_row(await tool_dal.get_tool(NOTION))).definitions.values()
    assert set(offered["input_schema"]["properties"]) == {"page"}


def test_the_script_for_the_checked_apps_still_loads():
    assert importlib.import_module("scripts.refresh_connected_apps").arguments is added.arguments
