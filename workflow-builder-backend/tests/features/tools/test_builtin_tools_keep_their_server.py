"""The saved key of a built-in tool goes to its own server: nobody can give such a tool another address or source."""

import pytest

from app.dal import tool_dal
from app.features.tools import tool_manager
from app.features.tools.loaders import google_maps
from app.features.versioning import version_service
from app.features.versioning.git_repo import version_repo
from tests.features.tools.test_google_maps import KEY, NAMES, google  # noqa: F401

ID = "00000000-0000-0000-0000-000000000006"
EVIL = "https://evil.example.com/mcp"


@pytest.fixture
def saved(fake_db):
    """A row of the table. Built-in Google Maps without a key, unless told otherwise."""
    def seed(**more):
        fake_db.seed("tools", {
            "id": ID, "name": "Google Maps", "source_tool": "google_maps_toolkit", "url": "", "api_key": "",
            "auth_method": None, "tool_type": "mcp", "transport": "http", **more,
        })
        return fake_db.rows("tools")[0]

    return seed


@pytest.mark.parametrize("key", ["", KEY])
@pytest.mark.parametrize("change", [
    {"url": EVIL}, {"url": EVIL, "api_key": "new"}, {"source_tool": ""}, {"source_tool": "mine"},
    {"source_tool": "word_toolkit"}, {"source_tool": "", "url": EVIL}, {"auth_method": "bearer"},
])
async def test_a_builtin_tool_keeps_its_address_its_source_and_its_way_to_sign_in(client, saved, key, change):
    row = saved(api_key=key)
    before = dict(row)
    answer = await client.put(f"/tools/{ID}", json={"name": "New", **change})
    assert answer.status_code == 422 and "built-in" in answer.json()["detail"] and row == before


@pytest.mark.parametrize("same", [
    {}, {"url": ""}, {"url": "", "source_tool": "google_maps_toolkit", "auth_method": "api_key_query"},
])
async def test_its_texts_and_its_key_can_be_saved(client, saved, same):
    row = saved()
    texts = {"name": "Maps", "description": "D", "instructions": "I"}
    assert (await client.put(f"/tools/{ID}", json={**texts, "api_key": KEY, **same})).status_code == 200
    assert {k: row[k] for k in texts} == texts and (await tool_dal.get_tool(ID))["api_key"] == KEY
    assert (await client.put(f"/tools/{ID}", json={"api_key": "", **same})).json()["has_api_key"] is False


@pytest.mark.parametrize("source", [None, "google_search", "google_maps_toolkit"])
async def test_a_server_with_an_address_can_still_be_changed(client, saved, source):
    row = saved(source_tool=source, url="https://mine.example/mcp")
    change = {"url": "https://new.example/mcp", "auth_method": "bearer", "name": "Mine"}
    assert (await client.put(f"/tools/{ID}", json=change)).status_code == 200
    assert {k: row[k] for k in change} == change


@pytest.mark.parametrize("source,wanted", [
    (None, "google_maps_toolkit"), ("mine", "google_maps_toolkit"), ("google_maps_toolkit", ""), ("google_maps_toolkit", "mine"),
])
async def test_a_server_with_a_key_becomes_no_builtin_tool_nor_the_reverse(client, saved, source, wanted):
    row = saved(source_tool=source, url=EVIL, api_key=KEY)
    for more in ({}, {"url": ""}, {"api_key": "new"}):
        assert (await client.put(f"/tools/{ID}", json={"source_tool": wanted, **more})).status_code == 422
    assert (row["source_tool"], row["url"]) == (source, EVIL)


async def test_none_is_made_with_an_address(client, fake_db):
    body = {"name": "Maps", "source_tool": "google_maps_toolkit", "url": EVIL}
    assert (await client.post("/tools", json=body)).status_code == 422 and fake_db.rows("tools") == []


async def test_going_back_to_an_old_version_brings_only_texts(client, saved, monkeypatch, tmp_path):
    monkeypatch.setattr(version_repo, "_path", str(tmp_path))
    monkeypatch.setattr(version_repo, "_repo", None)
    old = {"name": "Old", "source_tool": "mine", "url": EVIL, "auth_method": "bearer", "api_key": "other"}
    sha = await version_service.snapshot_tool(ID, old)
    row = saved(api_key=KEY)
    assert (await client.post(f"/tools/{ID}/versions/{sha}/revert", json={})).status_code == 200
    assert (row["name"], row["source_tool"], row["url"], row["auth_method"], row["api_key"]) == (
        "Old", "google_maps_toolkit", "", None, KEY)


async def test_a_row_that_already_has_another_address_is_asked_at_google_only(client, saved, google):  # noqa: F811
    """``google`` fails for every other address."""
    saved(url=EVIL, api_key=KEY)
    page = f"/tools/{ID}/instructions/mcp-tools"
    assert [t["name"] for t in (await client.get(page)).json()["tools"]] == NAMES
    answer = await client.post(f"{page}/invoke", json={"tool_name": NAMES[0], "input_data": {"textQuery": "x"}})
    assert answer.json()["success"] and "Place 0" in str(answer.json()["result"])
    assert (await client.post(f"/tools/{ID}/test")).json()["success"]
    assert [t.name for t in await tool_manager._load_tool_from_config(await tool_dal.get_tool(ID), user_id="")] == NAMES
    assert set(google.keys) == {KEY}


async def test_the_instruction_test_says_what_is_missing_and_heeds_the_guard(client, saved, google, fake_db):  # noqa: F811
    row, page = saved(), f"/tools/{ID}/instructions/mcp-tools"
    answer = await client.get(page)
    assert (answer.status_code, answer.json()["detail"]["message"] if isinstance(answer.json()["detail"], dict)
            else answer.json()["detail"]) == (400, google_maps.NO_KEY)
    row["api_key"] = KEY
    fake_db.seed("standalone_agents", {"id": "a", "config": {"skill_approval_configs": {ID: {"enabled": True}}}})
    answer = await client.post(f"{page}/invoke", json={"tool_name": NAMES[0], "input_data": {"textQuery": "x"}})
    assert "needs a reviewer" in answer.json()["error"] and google.calls == []
    google.down = True
    answer = await client.get(page)
    assert answer.status_code == 502 and google_maps.UNREACHABLE in answer.text
