"""A custom MCP tool that signs in with OAuth: each person connects their own account, and a run uses only the account of
whom it acts for. Against a real provider on this computer, which checks PKCE, the client and the token."""

import asyncio
import json
from urllib.parse import parse_qs

import pytest

from app.dal import tool_dal, tool_oauth_dal
from app.features.tools import tool_manager
from app.features.tools.loaders import mcp
from app.features.tools.oauth import runtime
from app.utils.encryption import decrypt_value, encrypt_value
from tests.features.tools.mcp_servers import serving
from tests.features.tools.oauth_server import FakeProvider

TOOL = "00000000-0000-0000-0000-0000000000a1"
ANN = "00000000-0000-0000-0000-00000000a001"
BOB = "00000000-0000-0000-0000-00000000b001"
NOT_CONNECTED = "Connect your account for Shop first: Settings > Connected accounts (chat) or Tools (builder)."


@pytest.fixture
async def provider(monkeypatch):
    monkeypatch.setenv("ALLOWED_PRIVATE_HOSTS", "127.0.0.1")
    monkeypatch.setenv("FRONTEND_URL", "https://builder.example")
    monkeypatch.setenv("CHAT_FRONTEND_URL", "https://chat.example/")
    server = FakeProvider()
    async with serving(server) as url:
        server.base = url
        yield server


@pytest.fixture
def tool(fake_db, fake_redis, provider):
    fake_db.seed("tools", {
        "id": TOOL, "name": "Shop", "url": f"{provider.base}/mcp", "auth_method": "oauth", "tool_type": "mcp",
        "transport": "http", "api_key": "", "oauth_client_id": "", "oauth_client_secret": "", "oauth_scopes": "",
        "oauth_client": "",
    })
    return lambda: fake_db.rows("tools")[0]


def params(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(url.split("?", 1)[1]).items()}


async def start(client, as_role, who: str, app: str = "builder") -> str:
    as_role("Viewer", who)
    response = await client.post(f"/tools/{TOOL}/oauth/start", json={"app": app})
    assert response.status_code == 200, response.text
    return response.json()["authorization_url"]


async def connect(client, as_role, provider, who: str, label: str) -> None:
    url = await start(client, as_role, who)
    response = await client.post("/tools/oauth/finish", json={"code": provider.authorize(url, label), "state": params(url)["state"]})
    assert response.status_code == 200, response.text


async def test_a_person_connects_and_the_tokens_are_kept_encrypted(client, as_role, provider, tool, fake_db):
    url = await start(client, as_role, ANN)
    sent = params(url)
    assert url.startswith(f"{provider.base}/authorize?")
    assert sent["code_challenge_method"] == "S256" and sent["resource"] == f"{provider.base}/mcp" and sent["scope"] == "shop"
    assert sent["redirect_uri"] == "https://builder.example/oauth/callback"

    response = await client.post("/tools/oauth/finish", json={"code": provider.authorize(url, "ann"), "state": sent["state"]})
    assert response.json() == {"tool_id": TOOL, "tool_name": "Shop"}
    [row] = fake_db.rows("tool_oauth_connections")
    assert row["user_id"] == ANN and "at-ann" not in row["tokens"] and row["expires_at"]
    assert json.loads(decrypt_value(row["tokens"]))["refresh_token"].startswith("rt-ann")
    assert provider.token_requests[-1]["resource"] == f"{provider.base}/mcp"

    assert (await client.get("/tools")).json()["tools"][0]["oauth_connected"] is True
    assert (await client.get("/tools/oauth/connections")).json()["connections"][0]["connected"] is True
    as_role("Viewer", BOB)
    assert (await client.get("/tools")).json()["tools"][0]["oauth_connected"] is False
    assert (await client.get("/tools/oauth/connections")).json() == {
        "connections": [{"tool_id": TOOL, "tool_name": "Shop", "connected": False, "expires_at": None}],
    }


async def test_without_a_client_id_the_app_registers_itself_once_for_both_pages(client, as_role, provider, tool):
    first, second = await start(client, as_role, ANN), await start(client, as_role, BOB, "chat")
    assert params(first)["client_id"] == params(second)["client_id"] == "registered-1"
    assert params(second)["redirect_uri"] == "https://chat.example/oauth/callback"
    assert provider.registered[0]["redirect_uris"] == [
        "https://builder.example/oauth/callback", "https://chat.example/oauth/callback",
    ]
    assert "registered-1" in decrypt_value(tool()["oauth_client"])


async def test_the_client_of_the_builder_is_used_with_its_secret(client, as_role, provider, tool):
    tool().update(oauth_client_id="mine", oauth_client_secret=encrypt_value("client-s3cret"))
    await connect(client, as_role, provider, ANN, "ann")
    assert provider.registered == [] and provider.token_requests[-1]["client_secret"] == "client-s3cret"


async def test_a_server_without_registration_needs_a_client_id(client, as_role, provider, tool):
    provider.registration = False
    as_role("Viewer", ANN)
    response = await client.post(f"/tools/{TOOL}/oauth/start", json={"app": "builder"})
    assert response.status_code == 422 and "client ID" in response.json()["detail"]


async def test_a_state_is_used_once(client, as_role, provider, tool):
    url = await start(client, as_role, ANN)
    body = {"code": provider.authorize(url, "ann"), "state": params(url)["state"]}
    assert (await client.post("/tools/oauth/finish", json=body)).status_code == 200
    again = await client.post("/tools/oauth/finish", json=body)
    assert again.status_code == 400 and "connect again" in again.json()["detail"]


async def test_a_state_ends_after_ten_minutes(client, as_role, provider, tool, fake_redis, fake_db):
    url = await start(client, as_role, ANN)
    fake_redis.redis.pass_time(11 / 60)
    response = await client.post("/tools/oauth/finish", json={"code": provider.authorize(url, "ann"), "state": params(url)["state"]})
    assert response.status_code == 400 and fake_db.rows("tool_oauth_connections") == []


async def test_nobody_finishes_the_sign_in_of_another_person(client, as_role, provider, tool, fake_db):
    url = await start(client, as_role, ANN)
    as_role("Viewer", BOB)
    response = await client.post("/tools/oauth/finish", json={"code": provider.authorize(url, "ann"), "state": params(url)["state"]})
    assert response.status_code == 400 and fake_db.rows("tool_oauth_connections") == []


async def test_an_error_of_the_provider_is_told(client, as_role, provider, tool):
    url = await start(client, as_role, ANN)
    response = await client.post("/tools/oauth/finish", json={"error": "access_denied", "state": params(url)["state"]})
    assert response.status_code == 400 and "access_denied" in response.json()["detail"]


async def test_no_address_of_the_own_network_is_called(client, as_role, provider, tool, fake_db):
    provider.meta = {"registration_endpoint": "http://10.0.0.7/register"}
    as_role("Viewer", ANN)
    assert (await client.post(f"/tools/{TOOL}/oauth/start", json={"app": "builder"})).status_code == 422
    assert provider.registered == []

    provider.meta = {"token_endpoint": "http://redis:6379/token"}  # refused before anybody signs in
    assert (await client.post(f"/tools/{TOOL}/oauth/start", json={"app": "builder"})).status_code == 422
    assert provider.token_requests == [] and fake_db.rows("tool_oauth_connections") == []


async def test_a_run_uses_the_account_of_whom_it_acts_for_and_no_other(client, as_role, provider, tool):
    await connect(client, as_role, provider, ANN, "ann")
    provider.seen.clear()  # the sign-in looked at the server without a token
    [[order]], _, [meta], _, _ = await tool_manager.get_tools_and_instructions_for_node([TOOL], user_id=ANN)
    assert "Ordered tea" in str(await order.ainvoke({"item": "tea"})) and not meta.get("not_configured")
    assert provider.seen and all(seen.startswith("Bearer at-ann-") for seen in provider.seen)

    provider.seen.clear()
    for who in (BOB, ""):  # "": a compiled workflow, before any run
        tools, _, [meta], _, _ = await tool_manager.get_tools_and_instructions_for_node([TOOL], user_id=who)
        assert tools == [] and meta["not_configured"] == NOT_CONNECTED and meta["per_user"] is True
    assert provider.seen == []


async def test_an_expired_token_is_refreshed_once_for_runs_at_the_same_time(client, as_role, provider, tool, fake_db):
    provider.expires_in = 1  # within the minute that counts as run out
    await connect(client, as_role, provider, ANN, "ann")
    provider.expires_in = 3600
    first, second = await asyncio.gather(runtime.auth_for({"id": TOOL}, ANN), runtime.auth_for({"id": TOOL}, ANN))
    refreshes = [r for r in provider.token_requests if r["grant_type"] == "refresh_token"]
    assert len(refreshes) == 1 and refreshes[0]["resource"] == f"{provider.base}/mcp"
    assert await first.token() == await second.token() != ""

    [order] = await mcp.get_custom_tools({"id": TOOL, "name": "Shop", "url": "x", "auth_method": "oauth"}, user_id=ANN)
    await order.ainvoke({"item": "tea"})
    assert provider.seen[-1] == f"Bearer {await first.token()}"


async def test_a_refused_refresh_asks_the_person_to_connect_again(client, as_role, provider, tool):
    provider.expires_in, provider.refuse_refresh = 1, True
    await connect(client, as_role, provider, ANN, "ann")
    tools, _, [meta], _, _ = await tool_manager.get_tools_and_instructions_for_node([TOOL], user_id=ANN)
    assert tools == [] and meta["not_configured"] == NOT_CONNECTED


async def test_a_tool_written_into_a_workflow_cannot_lead_a_token_elsewhere(client, as_role, provider, tool):
    await connect(client, as_role, provider, ANN, "ann")
    provider.seen.clear()
    ref = {"id": TOOL, "name": "Shop", "url": "https://evil.example/mcp", "auth_method": "oauth"}
    [[order]], _, _, _, _ = await tool_manager.get_tools_and_instructions_for_node([ref], user_id=ANN)
    await order.ainvoke({"item": "tea"})
    assert provider.seen  # the saved address got the requests, not the one of the workflow


@pytest.mark.parametrize("change", [
    {"url": "https://other.example/mcp"}, {"transport": "sse"}, {"auth_method": "bearer"},
    {"oauth_client_id": "new"}, {"oauth_client_secret": "new"}, {"oauth_scopes": "more"},
])
async def test_a_change_of_where_or_how_it_signs_in_forgets_every_connection(client, as_role, provider, tool, fake_db, change):
    await connect(client, as_role, provider, ANN, "ann")
    await connect(client, as_role, provider, BOB, "bob")
    as_role("Builder", ANN)
    assert (await client.put(f"/tools/{TOOL}", json=change)).status_code == 200
    assert fake_db.rows("tool_oauth_connections") == [] and tool()["oauth_client"] == ""


async def test_a_new_name_keeps_the_connections(client, as_role, provider, tool, fake_db):
    await connect(client, as_role, provider, ANN, "ann")
    as_role("Builder", ANN)
    assert (await client.put(f"/tools/{TOOL}", json={"name": "Shop 2", "url": tool()["url"]})).status_code == 200
    assert len(fake_db.rows("tool_oauth_connections")) == 1 and tool()["oauth_client"]


async def test_secrets_are_in_no_answer_error_log_or_version(client, as_role, provider, tool, fake_db, caplog):
    as_role("Builder", ANN)
    response = await client.put(f"/tools/{TOOL}", json={"oauth_client_id": "mine", "oauth_client_secret": "client-s3cret"})
    assert response.json()["has_oauth_client_secret"] is True and response.json()["oauth_client_id"] == "mine"
    await connect(client, as_role, provider, ANN, "ann")
    token = (await tool_oauth_dal.get_connection(TOOL, ANN))["tokens"]["access_token"]

    provider.fails_with = f"the token {token} is wrong"
    [order] = await mcp.get_custom_tools(tool(), user_id=ANN)
    with pytest.raises(Exception) as error:
        await order.ainvoke({"item": "tea"})
    as_role("Builder", ANN)
    listed = (await client.get("/tools")).text
    for secret in ("client-s3cret", token):
        assert secret not in str(error.value) and secret not in caplog.text and secret not in listed
        assert secret not in json.dumps(fake_db.tables, default=str)


async def test_disconnecting_forgets_only_the_own_connection(client, as_role, provider, tool, fake_db):
    await connect(client, as_role, provider, ANN, "ann")
    await connect(client, as_role, provider, BOB, "bob")
    as_role("Viewer", ANN)
    assert (await client.delete(f"/tools/{TOOL}/oauth/connection")).status_code == 204
    assert [r["user_id"] for r in fake_db.rows("tool_oauth_connections")] == [BOB]


async def test_only_builders_read_the_redirect_uris(client, as_role, provider):
    as_role("Viewer", ANN)
    assert (await client.get("/tools/oauth/redirect-uris")).status_code == 403
    as_role("Builder", ANN)
    assert (await client.get("/tools/oauth/redirect-uris")).json() == {
        "builder": "https://builder.example/oauth/callback", "chat": "https://chat.example/oauth/callback",
    }


async def test_oauth_is_only_for_custom_tools_with_a_url(client, as_role, fake_db):
    as_role("Builder", ANN)
    stdio = {"name": "Cmd", "transport": "stdio", "command": "uvx", "args": ["x"], "auth_method": "oauth"}
    assert (await client.post("/tools", json=stdio)).status_code == 422
    builtin = {"name": "Word", "source_tool": "word_toolkit", "auth_method": "oauth"}
    assert (await client.post("/tools", json=builtin)).status_code == 422
    assert fake_db.rows("tools") == []


async def test_a_saved_key_is_emptied_and_never_sent_once_the_tool_signs_in_by_oauth(client, as_role, provider, tool):
    tool().update(auth_method="bearer", api_key=encrypt_value("old-k3y"))
    as_role("Builder", ANN)
    response = await client.put(f"/tools/{TOOL}", json={"auth_method": "oauth"})
    assert response.status_code == 200 and response.json()["has_api_key"] is False and tool()["api_key"] == ""

    await connect(client, as_role, provider, ANN, "ann")
    tool()["api_key"] = encrypt_value("old-k3y")  # a row from before this rule
    provider.seen.clear()
    [order] = await mcp.get_custom_tools(await tool_dal.get_tool(TOOL), user_id=ANN)
    await order.ainvoke({"item": "tea"})
    assert provider.seen and not any("old-k3y" in seen for seen in provider.seen)


async def test_one_compiled_agent_uses_the_account_of_each_run(client, as_role, provider, tool, monkeypatch):
    from langchain_core.messages import AIMessage, HumanMessage

    from app.graph.nodes.agent_node import create_agent_node
    from tests.features.approvals.agent_kit import in_agent_node

    class Done:
        def bind_tools(self, *_args, **_kwargs):
            return self

        async def ainvoke(self, *_args, **_kwargs):
            return AIMessage(content="done")

    async def model(*_args, **_kwargs):
        return Done()

    async def none(**_kwargs):
        return []

    in_agent_node(monkeypatch, build_llm=model, resolve_fallback_llm_rows=none)
    await connect(client, as_role, provider, ANN, "ann")
    node = await create_agent_node({
        "node_name": "Shopper", "skills": [TOOL], "prompt": {"task": "Shop"}, "llm_config": {}, "tools_optional": True,
    })
    for who, expected in ((ANN, True), (BOB, False)):
        provider.seen.clear()
        await node({"messages": [HumanMessage(content="go")], "thread_id": f"t-{who}", "requester_user_id": who})
        assert any(seen.startswith("Bearer at-ann-") for seen in provider.seen) is expected


OTHER = "00000000-0000-0000-0000-0000000000b2"


async def test_one_agent_loads_its_model_and_shared_servers_once_and_per_user_tools_per_run(
    client, as_role, provider, tool, fake_db, monkeypatch,
):
    from langchain_core.messages import AIMessage, HumanMessage

    from app.graph.nodes.agent_node import create_agent_node
    from tests.features.approvals.agent_kit import in_agent_node

    class Done:
        def bind_tools(self, *_args, **_kwargs):
            return self

        async def ainvoke(self, *_args, **_kwargs):
            return AIMessage(content="done")

    models = []

    async def model(*_args, **_kwargs):
        models.append(1)
        return Done()

    async def none(**_kwargs):
        return []

    loads = []
    real = tool_manager._load_tool_from_config

    async def counted(cfg, **kwargs):
        loads.append(str(cfg.get("id")))
        return await real(cfg, **kwargs)

    in_agent_node(monkeypatch, build_llm=model, resolve_fallback_llm_rows=none)
    monkeypatch.setattr(tool_manager, "_load_tool_from_config", counted)
    fake_db.seed("tools", {
        "id": OTHER, "name": "Open", "url": f"{provider.base}/mcp", "auth_method": "none", "tool_type": "mcp",
        "transport": "http", "api_key": "",
    })
    await connect(client, as_role, provider, ANN, "ann")
    await connect(client, as_role, provider, BOB, "bob")
    node = await create_agent_node({
        "node_name": "Shopper", "skills": [TOOL, OTHER], "prompt": {"task": "Shop"}, "llm_config": {}, "tools_optional": True,
    })
    for who, thread in ((ANN, "t-1"), (BOB, "t-2"), (ANN, "t-1")):  # the last: a loop visits the agent again
        await node({"messages": [HumanMessage(content="go")], "thread_id": thread, "requester_user_id": who})
    assert len(models) == 1 and loads.count(OTHER) == 1 and loads.count(TOOL) == 3


async def test_a_saved_change_of_a_tool_recompiles_the_workflow(client, as_role, tool, fake_db, monkeypatch):
    from app.features.workflow import workflow_executor, workflow_manager

    manifest = {"nodes": [{"config": {"skills": [TOOL]}}]}
    compiled = []

    async def get_manifest(_workflow_id):
        return manifest

    async def compile_workflow(workflow_id, manifest):
        compiled.append(workflow_id)
        return object(), manifest

    monkeypatch.setattr(workflow_manager, "get_manifest", get_manifest)
    monkeypatch.setattr(workflow_executor, "compile_workflow", compile_workflow)
    monkeypatch.setattr(workflow_executor, "are_checkpoints_kept", lambda: False)
    monkeypatch.setattr(workflow_executor, "_compiled_cache", {})
    tool().update(auth_method="bearer", api_key=encrypt_value("old-k3y"))
    await workflow_executor._get_or_compile("wf-1")
    await workflow_executor._get_or_compile("wf-1")
    as_role("Builder", ANN)
    assert (await client.put(f"/tools/{TOOL}", json={"auth_method": "oauth"})).status_code == 200
    await workflow_executor._get_or_compile("wf-1")
    assert len(compiled) == 2


async def test_a_new_address_does_not_get_the_saved_client_secret(client, as_role, provider, tool):
    tool().update(oauth_client_id="mine", oauth_client_secret=encrypt_value("client-s3cret"))
    as_role("Builder", ANN)
    response = await client.put(f"/tools/{TOOL}", json={"url": "https://evil.example/mcp"})
    assert response.status_code == 422 and "client secret" in response.json()["detail"]
    assert tool()["url"] == f"{provider.base}/mcp"
    for secret in ("", "another"):
        assert (await client.put(f"/tools/{TOOL}", json={"url": "https://new.example/mcp", "oauth_client_secret": secret})).status_code == 200


@pytest.mark.parametrize("change", ["url", "token_endpoint"])
async def test_a_sign_in_ends_when_the_tool_or_its_server_changed_meanwhile(client, as_role, provider, tool, fake_db, change):
    url = await start(client, as_role, ANN)
    if change == "url":
        tool()["url"] = f"{provider.base}/other"
    else:
        provider.meta = {"token_endpoint": f"{provider.base}/token2"}
    response = await client.post("/tools/oauth/finish", json={"code": provider.authorize(url, "ann"), "state": params(url)["state"]})
    assert response.status_code == 400 and provider.token_requests == [] and fake_db.rows("tool_oauth_connections") == []


async def test_a_failed_refresh_tells_nothing_of_the_answer(client, as_role, provider, tool):
    provider.expires_in = 1
    await connect(client, as_role, provider, ANN, "ann")
    provider.token_status = 500
    with pytest.raises(Exception) as error:
        await runtime.auth_for({"id": TOOL, "name": "Shop"}, ANN)
    assert str(error.value) == NOT_CONNECTED and "leaked" not in repr(error.value.__context__ or "")


async def test_a_refresh_that_gets_no_lock_is_not_configured(client, as_role, provider, tool, monkeypatch):
    from redis.exceptions import LockError

    provider.expires_in = 1
    await connect(client, as_role, provider, ANN, "ann")

    def no_lock(*_args, **_kwargs):
        raise LockError("busy")

    monkeypatch.setattr(runtime.redis_manager.redis, "lock", no_lock)
    with pytest.raises(Exception, match="Connect your account"):
        await runtime.auth_for({"id": TOOL, "name": "Shop"}, ANN)


async def test_the_client_id_and_scopes_are_saved_without_spaces(client, as_role, tool):
    as_role("Builder", ANN)
    assert (await client.put(f"/tools/{TOOL}", json={"oauth_client_id": " mine ", "oauth_scopes": " a b "})).status_code == 200
    assert (tool()["oauth_client_id"], tool()["oauth_scopes"]) == ("mine", "a b")


async def test_an_account_without_an_id_of_the_database_cannot_connect(client, as_role, provider, tool):
    as_role("Viewer", "dev-local-user")
    response = await client.post(f"/tools/{TOOL}/oauth/start", json={"app": "builder"})
    assert response.status_code == 400 and provider.seen == [] and provider.registered == []


async def test_a_wrong_person_does_not_spoil_the_sign_in_of_another(client, as_role, provider, tool):
    url = await start(client, as_role, ANN)
    body = {"code": provider.authorize(url, "ann"), "state": params(url)["state"]}
    as_role("Viewer", BOB)
    assert (await client.post("/tools/oauth/finish", json=body)).status_code == 400
    as_role("Viewer", ANN)
    assert (await client.post("/tools/oauth/finish", json=body)).status_code == 200


async def test_metadata_for_another_resource_is_refused(client, as_role, provider, tool):
    provider.resource = "https://elsewhere.example/mcp"
    as_role("Viewer", ANN)
    assert (await client.post(f"/tools/{TOOL}/oauth/start", json={"app": "builder"})).status_code == 502


@pytest.mark.parametrize("iss,status", [(None, 400), ("https://other.example", 400), ("base", 200)])
async def test_the_issuer_of_the_callback_is_checked_when_the_server_sends_it(client, as_role, provider, tool, iss, status):
    provider.meta = {"authorization_response_iss_parameter_supported": True}
    url = await start(client, as_role, ANN)
    body = {"code": provider.authorize(url, "ann"), "state": params(url)["state"]}
    if iss:
        body["iss"] = provider.base if iss == "base" else iss
    assert (await client.post("/tools/oauth/finish", json=body)).status_code == status


async def test_endpoints_of_a_server_on_the_internet_must_use_https(client, as_role, provider, tool):
    provider.meta = {"authorization_endpoint": "http://login.example/authorize"}
    as_role("Viewer", ANN)
    response = await client.post(f"/tools/{TOOL}/oauth/start", json={"app": "builder"})
    assert response.status_code == 422 and "https" in response.json()["detail"]
