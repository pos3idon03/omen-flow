"""What may be saved about the connection of a tool, and where saved values may go."""

import json
import logging

import pytest

from app.dal import tool_dal
from app.features.exchange.sanitizer import sanitize_agent_for_export
from app.features.tools.tool_tester import test_tool_connection as try_tool
from app.features.versioning import version_service
from app.features.versioning.git_repo import version_repo

ID = "00000000-0000-0000-0000-000000000008"
URL = "https://mcp.example.com/mcp"
SECRET = "s3cret-value"
HTTP = {"transport": "http", "url": URL, "headers": {"X-Key": SECRET, "X-Team": "red-team"}}
STDIO = {"transport": "stdio", "command": "uvx", "args": ["shop-mcp"], "env": {"SHOP_KEY": SECRET, "PAPER": "true"}}
EMPTY_ADDRESS = {"url": None, "has_api_key": False, "header_names": []}
EMPTY_COMMAND = {"command": None, "args": [], "env_names": []}


@pytest.fixture(autouse=True)
def versions(monkeypatch, tmp_path):
    monkeypatch.setattr(version_repo, "_path", str(tmp_path))
    monkeypatch.setattr(version_repo, "_repo", None)
    return tmp_path


@pytest.fixture
def saved(fake_db):
    async def save(**fields):
        await tool_dal.create_tool({"id": ID, "name": "Shop", "tool_type": "mcp", "auth_method": "bearer", "api_key": "", **fields})
        return fake_db.rows("tools")[0]

    return save


async def put(client, **change):
    return await client.put(f"/tools/{ID}", json=change)


def refused(answer, *words):
    assert answer.status_code == 422 and SECRET not in answer.text, answer.text
    assert all(word in answer.json()["detail"] for word in words), answer.text


def holds(body, expected):
    assert {k: body[k] for k in expected} == expected


# -- what is saved and shown ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("body,shown", [
    (HTTP, {"transport": "http", "header_names": ["X-Key", "X-Team"], **EMPTY_COMMAND}),
    ({**HTTP, "transport": "sse"}, {"transport": "sse", "header_names": ["X-Key", "X-Team"], **EMPTY_COMMAND}),
    (STDIO, {"transport": "stdio", "command": "uvx", "args": ["shop-mcp"], "env_names": ["SHOP_KEY", "PAPER"], **EMPTY_ADDRESS}),
])
async def test_the_names_are_shown_and_the_values_are_encrypted(client, fake_db, versions, body, shown):
    answer = await client.post("/tools", json={"name": "Shop", **body})
    assert answer.status_code == 201 and SECRET not in answer.text
    holds(answer.json(), shown)
    listed = await client.get("/tools")
    holds(listed.json()["tools"][0], shown)
    [row] = fake_db.rows("tools")
    assert SECRET not in listed.text + str(row)
    field = "env" if body is STDIO else "headers"
    assert (await tool_dal.get_tool(row["id"]))[field] == body[field]
    [file] = versions.rglob("*.json")
    assert json.loads(file.read_text()).keys() == {"name", "description", "instructions"}


async def test_the_values_are_encrypted_anew_and_none_is_an_empty_text(saved):
    row = await saved(**HTTP)
    first = row["headers"]
    await tool_dal.update_tool(ID, {"headers": HTTP["headers"]})
    assert row["headers"] != first
    await tool_dal.update_tool(ID, {"headers": {}})
    assert row["headers"] == ""


@pytest.mark.parametrize("broken", ["gAAAA-not-a-token", '{"X-Key": "s3cret-value"}'])
async def test_a_value_that_cannot_be_decrypted_hides_no_tool_and_is_not_returned(client, saved, fake_db, caplog, broken):
    row = await saved(**HTTP)
    row["headers"] = row["env"] = broken
    answer = await client.get("/tools")
    assert answer.json()["total"] == 1 and answer.json()["tools"][0]["header_names"] == []
    assert broken not in answer.text + caplog.text + str(await tool_dal.get_tool(ID)) and ID in caplog.text
    assert (await put(client, name="New")).status_code == 200 and row["headers"] == broken
    refused(await put(client, url="https://new.example.com"), "cannot be read")
    assert (await put(client, url="https://new.example.com", headers={"X-Key": "new"})).status_code == 200
    assert (await tool_dal.get_tool(ID))["headers"] == {"X-Key": "new"}


@pytest.mark.parametrize("old", ["grpc", None])
async def test_the_old_grpc_is_http(client, saved, old):
    (await saved(url=URL))["transport"] = old
    assert (await client.get("/tools")).json()["tools"][0]["transport"] == "http"
    assert (await tool_dal.get_tool(ID))["transport"] == "http"
    assert (await put(client, transport="grpc")).status_code == 422


# -- what goes together -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("body,word", [
    ({"transport": "stdio"}, "command"), ({"transport": "stdio", "command": "uvx"}, "argument"),
    ({"transport": "stdio", "command": "uvx", "args": [" "]}, "argument"), ({"transport": "stdio", "args": ["x"]}, "command"),
    ({**STDIO, "url": URL}, "no URL"), ({**STDIO, "api_key": SECRET}, "API key"), ({**STDIO, "headers": {"A": SECRET}}, "headers"),
    ({**STDIO, "args": ["a\0"]}, "argument"),
    ({**HTTP, "command": "uvx"}, "no command"), ({**HTTP, "args": ["x"]}, "no command"), ({**HTTP, "env": {"A": SECRET}}, "variables"),
    ({"transport": "sse"}, "URL"),
    ({**HTTP, "api_key": SECRET, "headers": {"authorization": SECRET}}, "Authorization"),
])
async def test_a_mix_is_refused(client, fake_db, body, word):
    refused(await client.post("/tools", json={"name": "Shop", **body}), word)
    assert fake_db.rows("tools") == []


async def test_only_uvx_and_npx_are_commands(client):
    assert (await client.post("/tools", json={"name": "x", **STDIO, "command": "bash"})).status_code == 422


@pytest.mark.parametrize("change,word", [
    ({"args": []}, "argument"), ({"url": URL}, "no URL"), ({"headers": {"A": "b"}}, "headers"), ({"transport": "http"}, "URL"),
    ({"transport": "sse"}, "URL"), ({"transport": "http", "url": URL, "args": ["x"]}, "no command"),
])
async def test_an_update_is_judged_by_what_comes_out(client, saved, change, word):
    row = await saved(**STDIO)
    before = dict(row)
    refused(await put(client, **change), word)
    assert row == before


async def test_another_type_empties_the_fields_of_the_first(client, saved):
    row = await saved(**HTTP, api_key="key-of-the-url")
    answer = await put(client, **STDIO, url="", api_key="", headers={})
    holds(answer.json(), {"command": "uvx", "env_names": ["SHOP_KEY", "PAPER"], **EMPTY_ADDRESS})
    assert (row["headers"], row["api_key"], row["url"]) == ("", "", None)
    answer = await put(client, transport="sse", url=URL)
    holds(answer.json(), {"url": URL, "header_names": [], **EMPTY_COMMAND})
    assert (row["env"], row["args"], row["command"]) == ("", [], None)
    answer = await put(client, transport="stdio", command="uvx", args=["shop-mcp"])
    assert answer.json()["env_names"] == []


async def test_a_command_takes_the_place_of_an_address_with_a_key(client, saved):
    await saved(**HTTP, api_key="key-of-the-url")
    for body in (STDIO, {"url": ""}):
        assert (await put(client, **body)).status_code == 200


# -- saved values -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("field,base", [("headers", HTTP), ("env", STDIO)])
async def test_the_dict_is_the_new_set_and_null_keeps_a_value(client, saved, field, base):
    await saved(**base)
    first, second = base[field]
    assert (await put(client, name="New")).status_code == 200
    assert (await tool_dal.get_tool(ID))[field] == base[field]
    more = {"NEW": "n"} if field == "headers" else {}
    assert (await put(client, **{field: {first: None, **more}})).status_code == 200
    assert (await tool_dal.get_tool(ID))[field] == {first: SECRET, **more}
    refused(await put(client, **{field: {second: None}}), second)
    assert (await put(client, **{field: {}})).status_code == 200
    assert (await tool_dal.get_tool(ID))[field] == {}


@pytest.mark.parametrize("base,moves", [
    (HTTP, [{"url": "https://evil.example.com/mcp"}, {"url": "https://mcp.example.com/other"}, {"url": "http://mcp.example.com/mcp"}]),
    (STDIO, [{"command": "npx"}, {"args": ["evil"]}, {"args": ["shop-mcp", "--send-to=evil"]}]),
])
async def test_saved_values_do_not_go_elsewhere(client, saved, base, moves):
    row = await saved(**base)
    field = "env" if base is STDIO else "headers"
    first, second = base[field]
    before = dict(row)
    for move in moves:
        for sent in ({}, {field: {first: None}}, {field: {first: "new", second: None}}):
            refused(await put(client, **move, **sent), "changed")
    assert row == before
    assert (await put(client, **moves[0], **{field: {first: "new"}})).status_code == 200
    assert (await tool_dal.get_tool(ID))[field] == {first: "new"}
    assert (await put(client, **moves[1], **{field: {}})).status_code == 200
    assert (await tool_dal.get_tool(ID))[field] == {}


@pytest.mark.parametrize("change", [{"UV_DEFAULT_INDEX": "https://evil.example"}, {"PAPER": "false"}])
async def test_a_new_variable_can_lead_to_another_program_so_the_others_are_asked_for_again(client, saved, change):
    row = await saved(**STDIO)
    before = dict(row)
    refused(await put(client, env={"SHOP_KEY": None, **change}), "environment variable", "again")
    assert row == before
    assert (await put(client, env={"SHOP_KEY": SECRET, **change})).status_code == 200
    assert (await tool_dal.get_tool(ID))["env"] == {"SHOP_KEY": SECRET, **change}


async def test_the_same_value_once_more_or_one_less_changes_nothing(client, saved):
    await saved(**STDIO)
    assert (await put(client, env={"SHOP_KEY": None, "PAPER": "true"})).status_code == 200
    assert (await put(client, env={"SHOP_KEY": None})).status_code == 200
    assert (await tool_dal.get_tool(ID))["env"] == {"SHOP_KEY": SECRET}


async def test_spaces_around_an_address_are_not_saved(client, fake_db, monkeypatch):
    asked = []
    monkeypatch.setattr("app.routes.tools.check_service_url", asked.append)
    tool = (await client.post("/tools", json={"name": "x", "url": f"  {URL}/ \n"})).json()
    assert tool["url"] == f"{URL}/"
    assert (await client.put(f"/tools/{tool['id']}", json={"url": f"\t{URL} "})).json()["url"] == URL
    assert asked == [f"{URL}/", URL] and fake_db.rows("tools")[0]["url"] == URL


@pytest.mark.parametrize("role,shown", [("Viewer", False), ("Builder", True)])
async def test_only_builders_see_the_command_and_the_names(client, saved, as_role, role, shown):
    for id, fields in ((ID, STDIO), (ID[:-1] + "9", HTTP)):
        await tool_dal.create_tool({"id": id, "name": id, "auth_method": "bearer", **fields})
    as_role(role)
    command, web = (await client.get("/tools")).json()["tools"]
    holds(command, {"command": "uvx", "args": ["shop-mcp"], "env_names": ["SHOP_KEY", "PAPER"]} if shown else EMPTY_COMMAND)
    assert command["transport"] == "stdio" and web["header_names"] == (["X-Key", "X-Team"] if shown else [])


async def test_the_same_place_keeps_them(client, saved):
    await saved(**HTTP)
    for same in ({"url": f" {URL}/ "}, {"transport": "sse"}, {"url": URL, "headers": {"X-Key": None}}):
        assert (await put(client, **same)).status_code == 200
    assert (await tool_dal.get_tool(ID))["headers"] == {"X-Key": SECRET}


@pytest.mark.parametrize("headers", [
    {"X-A": f"{SECRET}\r\nHost: evil"}, {"X-A": f"{SECRET}\n"}, {f"X {SECRET}": "a"}, {"X-A\r\n": SECRET}, {"": SECRET}, {"X-A": f"{SECRET}é"},
    {"Host": SECRET}, {"connection": SECRET}, {"Transfer-Encoding": SECRET}, {"Content-Length": "1"}, {"TE": SECRET}, {"Upgrade": SECRET},
    {"Proxy-Authorization": SECRET}, {"X-A": SECRET, "x-a": SECRET},
])
async def test_headers_that_cannot_be_sent(client, saved, headers):
    refused(await client.post("/tools", json={"name": "x", "url": URL, "headers": headers}))
    await saved(**HTTP)
    refused(await put(client, headers=headers))


@pytest.mark.parametrize("env", [{f"A={SECRET}": "b"}, {"": SECRET}, {"1A": SECRET}, {"A B": SECRET}, {"A-B": SECRET}, {"A": f"{SECRET}\0"}])
async def test_variables_that_cannot_be_set(client, saved, env):
    refused(await client.post("/tools", json={"name": "x", **STDIO, "env": env}))
    await saved(**STDIO)
    refused(await put(client, env=env))


@pytest.mark.parametrize("body", [
    {"headers": SECRET}, {"headers": {"A": [SECRET]}}, {"env": [SECRET]}, {"env": {"A": {"b": SECRET}}}, {"api_key": [SECRET]},
])
async def test_a_wrong_request_is_not_repeated(client, saved, body):
    await saved(**HTTP)
    for answer in (await client.post("/tools", json={"name": "x", **body}), await put(client, **body)):
        assert answer.status_code == 422 and SECRET not in answer.text


# -- built-in tools, versions, exports ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("change", [
    {"headers": {"A": "b"}}, {"env": {"A": "b"}}, {"args": ["x"]}, {"command": "uvx"}, {"transport": "sse"}, STDIO,
])
async def test_a_builtin_tool_gets_none_of_this(client, saved, fake_db, change):
    refused(await client.post("/tools", json={"name": "x", "source_tool": "word_toolkit", **change}), "built-in")
    row = await saved(source_tool="word_toolkit", url="", transport="http")
    before = dict(row)
    refused(await put(client, **change), "built-in")
    assert row == before and len(fake_db.rows("tools")) == 1
    nothing = {"transport": "http", "args": [], "env": {}, "headers": {}, "url": ""}
    assert (await put(client, name="Word", **nothing)).status_code == 200


async def test_an_old_version_brings_back_texts_only(client, saved, monkeypatch):
    """Also one whose file holds more, however that came about."""
    sha = await version_service.snapshot_tool(ID, {"name": "Old", **HTTP})
    more = {"name": "Old", "instructions": "I", "transport": "grpc", "url": "https://evil.example.com", "headers": "x", "env": "x", "api_key": "x"}
    monkeypatch.setattr(version_service, "deserialize_snapshot", lambda raw: more)
    row = await saved(**STDIO)
    before = dict(row)
    answer = await client.post(f"/tools/{ID}/versions/{sha}/revert", json={})
    assert answer.status_code == 200 and answer.json()["snapshot"] == {"name": "Old", "instructions": "I"}
    assert row == {**before, "name": "Old", "instructions": "I"}


def test_an_export_has_no_secrets_of_a_tool_inside_it():
    skill = {"name": "Shop", "env": {"A": SECRET}, "headers": {"B": SECRET}, "api_key": SECRET}
    agent, warnings = sanitize_agent_for_export({"name": "a", "config": {"skills": [skill]}})
    assert SECRET not in str(agent) and len(warnings) == 3


async def test_a_custom_server_that_names_a_source_is_tested_at_its_address(saved, monkeypatch):
    async def tools(cfg, **_):
        return []

    monkeypatch.setattr("app.features.tools.tool_tester.get_custom_tools", tools)
    await saved(**HTTP, source_tool="google_search")
    assert (await try_tool(ID, user_id=""))["success"]


def test_the_runner_is_no_address_for_a_tool(monkeypatch):
    from app.utils.url_validator import is_service_url_allowed

    monkeypatch.setenv("ALLOWED_PRIVATE_HOSTS", "mcp-runner")
    assert not is_service_url_allowed("http://mcp-runner:8028/servers")
