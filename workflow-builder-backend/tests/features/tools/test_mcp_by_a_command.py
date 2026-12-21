"""A tool that is a command (uvx, npx): the runner service starts it, and the app speaks to it there."""

import logging
import re
from pathlib import Path

import pytest

from app.dal import tool_dal
from app.features.approvals.without_reviewer import guarded_anywhere
from app.features.tools import tool_manager
from app.features.tools.loaders import mcp, mcp_runner
from tests.features.tools.mcp_servers import FakeRunner, serving

ID = "00000000-0000-0000-0000-000000000007"
KEY = "runner-key-123"
SECRET = "s3cret key/+1"
CFG = {"id": ID, "name": "Shop", "transport": "stdio", "command": "uvx", "args": ["shop-mcp"],
       "env": {"SHOP_KEY": SECRET, "PAPER": "1"}}


@pytest.fixture
async def runner(monkeypatch):
    fake = FakeRunner(KEY)
    monkeypatch.setattr(mcp_runner, "enforce_auth", lambda: True)
    monkeypatch.setenv("JWT_SECRET", "own-jwt-secret")
    monkeypatch.setenv("MCP_RUNNER_API_KEY", KEY)
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")  # an outside proxy is not asked
    async with serving(fake) as url:
        monkeypatch.setenv("MCP_RUNNER_URL", url)
        yield fake


@pytest.fixture
def quick(monkeypatch):
    """The retries follow at once."""
    load = mcp.load_mcp_tools_with_retry
    monkeypatch.setattr(mcp, "load_mcp_tools_with_retry", lambda name, connect: load(name, connect, delay=0))


async def test_an_agent_can_use_it(runner, fake_db):
    await tool_dal.create_tool(CFG)
    [[tool]], _, [meta], _, failed = await tool_manager.get_tools_and_instructions_for_node([ID], user_id="")
    assert runner.put == [{"command": "uvx", "args": ["shop-mcp"], "env": CFG["env"]}]
    assert "Ordered tea" in str(await tool.ainvoke({"item": "tea"}))
    assert runner.ran == ["tea"] and failed == [] and meta["tool_names"] == ["order"] and meta["has_no_loader"] is False
    assert SECRET not in str(meta)


async def test_the_test_and_the_page_of_instructions_use_it_too(runner, fake_db, client):
    await tool_dal.create_tool(CFG)
    assert (await client.post(f"/tools/{ID}/test")).json()["details"]["tool_count"] == 1
    page = f"/tools/{ID}/instructions/mcp-tools"
    assert [t["name"] for t in (await client.get(page)).json()["tools"]] == ["order"]
    answer = (await client.post(f"{page}/invoke", json={"tool_name": "order", "input_data": {"item": "tea"}})).json()
    assert answer["success"] and runner.ran == ["tea"]


@pytest.mark.parametrize("when", ["initialize", "tools/call"])
async def test_a_call_after_a_restart_is_made_once_more(runner, when):
    [tool] = await mcp.load_mcp_tool(CFG, user_id="")
    runner.forget_at = (when,)
    assert "Ordered tea" in str(await tool.ainvoke({"item": "tea"}))
    assert runner.ran == ["tea"] and len(runner.put) == 2


async def test_it_is_made_only_once_more(runner):
    [tool] = await mcp.load_mcp_tool(CFG, user_id="")
    runner.restart()
    runner.ID = "another"  # so that the address of the tool stays unknown
    runner.requests.clear()
    with pytest.raises(Exception, match="does not know"):
        await tool.ainvoke({"item": "tea"})
    assert runner.requests == ["initialize"] * 2 and runner.ran == []


@pytest.mark.parametrize("status", [400, 403, 500, 502, 503])
async def test_no_other_failure_is_tried_again(runner, status):
    [tool] = await mcp.load_mcp_tool(CFG, user_id="")
    runner.status_at = {"tools/call": status}
    runner.requests.clear()
    with pytest.raises(Exception, match=str(status)):
        await tool.ainvoke({"item": "tea"})
    assert runner.requests.count("tools/call") == 1 and len(runner.put) == 1


async def test_a_restart_after_the_order_places_no_second_one(runner):
    """The library asks for the list of tools after the call, to check the answer. That 404 says nothing about the call."""
    [tool] = await mcp.load_mcp_tool(CFG, user_id="")
    runner.forget_at = ("tools/call after",)
    runner.requests.clear()
    with pytest.raises(Exception):
        await tool.ainvoke({"item": "tea"})
    assert runner.ran == ["tea"] and runner.requests[-1] == "tools/list" and len(runner.put) == 1


async def test_what_the_tool_says_is_clean_and_starts_nothing_again(runner, caplog):
    runner.fails_with = f"Session terminated 404 {SECRET} 1 of 21"
    [tool] = await mcp.load_mcp_tool(CFG, user_id="")
    tool.handle_tool_error = False
    with pytest.raises(Exception) as error:
        await tool.ainvoke({"item": "tea"})
    assert SECRET not in str(error.value) and "*** *** of 21" in str(error.value)
    assert runner.ran == ["tea"] and len(runner.put) == 1 and SECRET not in caplog.text


@pytest.mark.parametrize("method", ["tools/call", "initialize"])
async def test_an_answer_that_ends_without_a_word_holds_up_nobody_and_is_not_asked_for_again(runner, monkeypatch, method):
    """The MCP library swallows the end of the stream, and would wait for ever."""
    monkeypatch.setattr(mcp, "get_mcp_call_timeout", lambda: 0.5)
    [tool] = await mcp.get_custom_tools(CFG, user_id="")
    runner.silent_at = method
    runner.requests.clear()
    with pytest.raises(TimeoutError, match="did not answer"):
        await tool.ainvoke({"item": "tea"})
    assert runner.requests.count(method) == 1 and len(runner.put) == 1


async def test_neither_does_a_list_of_tools_that_never_comes(runner, monkeypatch, fake_db, client):
    await tool_dal.create_tool(CFG)
    monkeypatch.setattr(mcp, "LIST_SECONDS", 0.5)
    runner.silent_at = "tools/list"
    page = f"/tools/{ID}/instructions/mcp-tools"
    for answer in (await client.post(f"/tools/{ID}/test"), await client.get(page),
                   await client.post(f"{page}/invoke", json={"tool_name": "order", "input_data": {"item": "tea"}})):
        assert "did not answer in" in answer.text


@pytest.mark.parametrize("enforced,secret", [(False, "own-jwt-secret"), (True, ""), (True, mcp_runner.PUBLIC_JWT_SECRET)])
async def test_no_command_runs_while_anybody_can_sign_a_token(runner, quick, monkeypatch, caplog, enforced, secret):
    """The package could call the app as an administrator."""
    monkeypatch.setattr(mcp_runner, "enforce_auth", lambda: enforced)
    monkeypatch.setenv("JWT_SECRET", secret)
    monkeypatch.delenv("AUTH_JWT_SECRET", raising=False)
    with pytest.raises(mcp_runner.RunnerError, match="openssl rand -hex 32.*sign in again") as error:
        await mcp.get_custom_tools(CFG, user_id="")
    assert error.value.final and "JWT_SECRET" in str(error.value)
    assert await mcp.load_mcp_tool(CFG, user_id="") is None and runner.put == []


def test_the_public_secret_is_the_one_of_the_compose_file():
    compose = Path(__file__).resolve().parents[4] / "docker-compose.yml"
    if not compose.exists():
        pytest.skip("only the backend is here")
    defaults = re.findall(r"\$\{JWT_SECRET:?-([^}]+)\}", compose.read_text())
    assert defaults and set(defaults) == {mcp_runner.PUBLIC_JWT_SECRET}


async def test_values_that_cannot_be_read_start_nothing(runner, fake_db, client):
    await tool_dal.create_tool(CFG)
    fake_db.rows("tools")[0]["env"] = "gAAAA-of-another-key"
    page, told = f"/tools/{ID}/instructions/mcp-tools", "The saved values of this tool cannot be read. Please enter them again."
    for answer in (await client.post(f"/tools/{ID}/test"), await client.get(page),
                   await client.post(f"{page}/invoke", json={"tool_name": "order", "input_data": {}})):
        assert told in answer.text
    tools, _, [meta], _, _ = await tool_manager.get_tools_and_instructions_for_node([ID], user_id="")
    assert tools == [] and meta["not_configured"] == told and runner.put == []
    assert (await client.put(f"/tools/{ID}", json={"env": CFG["env"]})).status_code == 200
    assert (await client.post(f"/tools/{ID}/test")).json()["success"]


@pytest.mark.parametrize("status,times", [(422, 1), (403, 1), (502, 3), (503, 3), (504, 1)])
async def test_a_server_that_does_not_start(runner, quick, caplog, status, times):
    caplog.set_level(logging.DEBUG)
    runner.answer = (status, {"detail": f"No package. {SECRET} and s3cret%20key/%2B1 and 1"})
    assert await mcp.load_mcp_tool(CFG, user_id="") is None
    assert len(runner.put) == times and "s3cret" not in caplog.text
    assert ("MCP_RUNNER_API_KEY" if status == 403 else "No package. ***") in caplog.text


async def test_a_list_of_wrong_fields_is_not_passed_on(runner, fake_db, client):
    await tool_dal.create_tool(CFG)
    runner.answer = (422, {"detail": [{"input": "abc"}]})
    assert (await client.post(f"/tools/{ID}/test")).json()["message"] == (
        "MCP connection failed: The MCP server was not started. The service that runs MCP servers answered with status 422.")


@pytest.mark.parametrize("env,tries", [({"MCP_RUNNER_API_KEY": ""}, 1), ({"MCP_RUNNER_URL": "http://127.0.0.1:1"}, 3)])
async def test_without_the_service_people_are_told_what_to_turn_on(runner, quick, monkeypatch, fake_db, client, caplog, env, tries):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    await tool_dal.create_tool(CFG)
    told = [(await client.post(f"/tools/{ID}/test")).text, (await client.get(f"/tools/{ID}/instructions/mcp-tools")).text]
    assert all("profile 'mcp-runner'" in text and "MCP_RUNNER_API_KEY" in text for text in told)
    caplog.clear()
    assert await mcp.load_mcp_tool(CFG, user_id="") is None
    assert caplog.text.count("MCP tool load 'Shop' failed") == (tries if tries > 1 else 0)
    assert "MCP_RUNNER_API_KEY" in caplog.text and runner.put == []


async def test_the_service_gets_more_time_than_it_takes_itself():
    assert mcp_runner._START_SECONDS > 120


async def test_a_workflow_cannot_bring_a_command_or_secrets_of_its_own(runner, fake_db):
    ref = {**CFG, "id": "inline", "source_tool": ""}
    loaded, _, [meta], _, _ = await tool_manager.get_tools_and_instructions_for_node([ref], user_id="")
    assert loaded == [] and meta["has_no_loader"] is True and runner.put == []
    [config] = await tool_manager._resolve_tool_refs([{"id": "i", "url": "https://x.example", "headers": {"A": "b"}, "env": {"A": "b"}}])
    assert config.keys() == {"id", "url"}


async def test_one_with_the_name_of_an_old_source_is_not_gone(fake_db):
    await tool_dal.create_tool({**CFG, "source_tool": "google_search"})
    assert len(await tool_manager._resolve_tool_refs([ID])) == 1


def entry(id, command, *args):
    return {"id": id, "command": command, "args": list(args), "url": None, "source_tool": None}


def guarded_with(fake_db, one, other):
    """Whether a reviewer in front of ``one`` also guards ``other``."""
    rows = [entry("one", *one), entry("other", *other), {"id": "web", "url": "https://x.example", "source_tool": None}]
    fake_db.seed("standalone_agents", {"id": "a", "config": {"skill_approval_configs": {"one": {"enabled": True}}}})
    found = guarded_anywhere(rows)
    assert "one" in found and "web" not in found
    return "other" in found


UVX = ("uvx", "shop-mcp")
NPX = ("npx", "@shop/mcp")


@pytest.mark.parametrize("one,other", [
    *[(UVX, ("uvx", *line.split())) for line in (
        "shop-mcp serve --live", "shop-mcp@1.2", "shop-mcp@latest", "shop-mcp==1", "shop-mcp[cli]>=1,<2", "Shop_MCP", "shop.mcp", "shop--mcp",
        "--python 3.12 shop-mcp", "-p 3.12 shop-mcp", "--python=3.12 shop-mcp", "--with extra shop-mcp", "-w extra shop-mcp",
        "--with-editable ./x shop-mcp", "--with-requirements r.txt shop-mcp", "--index https://x shop-mcp", "--index-url https://x shop-mcp",
        "-i https://x shop-mcp", "--default-index https://x shop-mcp", "--extra-index-url https://x shop-mcp", "--refresh -q shop-mcp",
        "--from shop-mcp serve", "--from=shop-mcp==2 serve", "--from Shop_Mcp[cli] -p 3.12 serve", "-- shop-mcp",
    )],
    *[(NPX, ("npx", *line.split())) for line in (
        "-y @shop/mcp", "--yes @shop/mcp@1.2 --live", "@shop/mcp@latest", "@SHOP/mcp", "--registry https://x @shop/mcp", "--registry=https://x @shop/mcp",
        "-p @shop/mcp serve", "--package @shop/mcp@1 serve", "--package=@shop/mcp -- serve", "-p other -p @shop/mcp serve", "-y -- @shop/mcp",
    )],
])
def test_a_reviewer_also_guards_another_entry_that_starts_the_same_package(fake_db, one, other):
    assert guarded_with(fake_db, one, other)


@pytest.mark.parametrize("one,other", [
    *[(UVX, ("uvx", *line.split())) for line in (
        "shop", "--python 3.12 other", "--with shop-mcp other", "--from other shop-mcp", "-p 3.12 other serve shop-mcp",
    )],
    *[(NPX, ("npx", *line.split())) for line in ("@shop/other", "mcp", "-y other @shop/mcp", "-p other @shop/mcp", "--registry https://x other")],
    (UVX, ("npx", "shop-mcp")), (("uvx", "--python", "3.12", "a"), ("uvx", "--python", "3.12", "b")),
])
def test_but_no_entry_of_another_package(fake_db, one, other):
    assert not guarded_with(fake_db, one, other)


@pytest.mark.parametrize("unsure", [
    ("uvx", "--new-option", "shop-mcp", "x"), ("uvx", "git+https://x.example/shop"), ("uvx", "--from", "git+https://x.example/shop", "serve"),
    ("uvx", "--from", "./shop", "serve"), ("uvx", "--from", "shop @ https://x.example/a", "serve"), ("uvx", "shop.whl"),
    ("uvx", "--with", "shop-mcp", "python", "-m", "shop"), ("uvx", "-p3.12", "other"), ("uvx", "--from"), ("uvx", "--refresh"),
    ("npx", "--new-option", "x", "other"), ("npx", "github:shop/mcp"), ("npx", "shop/mcp"), ("npx", "./shop"), ("npx", "https://x.example/a.tgz"),
    ("npx", "a.tgz"), ("npx", "a@npm:@shop/mcp"), ("npx", "-c", "shop"), ("npx", "-p", "other", "-c", "shop"), ("npx", "-yq", "other"),
])
def test_a_package_that_cannot_be_told_may_be_any(fake_db, unsure):
    for known in (UVX, NPX, unsure):
        assert guarded_with(fake_db, known, unsure) and guarded_with(fake_db, unsure, known)
