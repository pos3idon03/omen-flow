"""A custom MCP server with the older transport SSE, and the headers that somebody entered for a server."""

import logging

import pytest

from app.features.tools.loaders import mcp
from app.utils.errors import AddressNotAllowedError
from tests.features.tools.mcp_servers import serving, shop

SECRET = "s3cret-value"
HEADERS = {"X-Shop": SECRET, "Accept-Language": "el"}


def recorded(app, seen):
    async def run(scope, receive, send):
        if scope["type"] == "http":
            seen.append((scope["method"], scope["path"], {k.decode(): v.decode() for k, v in scope["headers"]}))
        await app(scope, receive, send)

    return run


@pytest.fixture
def own_network(monkeypatch):
    monkeypatch.setenv("ALLOWED_PRIVATE_HOSTS", "127.0.0.1")


@pytest.mark.parametrize("transport,path", [("sse", "/sse"), ("http", "/mcp")])
async def test_its_tool_runs_and_every_request_has_the_headers(own_network, transport, path):
    ran, seen = [], []
    server = shop(ran)
    async with serving(recorded(server.sse_app() if transport == "sse" else server.streamable_http_app(), seen)) as url:
        cfg = {"name": "Shop", "transport": transport, "url": url + path, "headers": HEADERS, "api_key": "k3y-of-it", "auth_method": "bearer"}
        [tool] = await mcp.load_mcp_tool(cfg, user_id="")
        assert "Ordered tea" in str(await tool.ainvoke({"item": "tea"}))
    assert ran == ["tea"] and {m for m, _, _ in seen} >= ({"GET", "POST"} if transport == "sse" else {"POST"})
    for _, _, headers in seen:
        assert (headers["x-shop"], headers["accept-language"], headers["authorization"]) == (SECRET, "el", "Bearer k3y-of-it")


async def test_each_connection_is_checked(monkeypatch):
    """By the address that was entered, and again by the client, for the stream and for what is sent to the server."""
    with pytest.raises(AddressNotAllowedError):
        await mcp.get_custom_tools({"transport": "sse", "url": "http://127.0.0.1:1/sse"}, user_id="")
    conn = mcp.build_mcp_connection("https://mcp.example/sse", transport="sse")
    assert conn["transport"] == "sse" and conn["httpx_client_factory"] is mcp.checked_client

    ran, seen = [], []
    monkeypatch.setattr(mcp, "check_service_url", lambda url: None)
    monkeypatch.setattr("app.utils.url_validator._resolve_host", lambda host: ["127.0.0.1"])
    monkeypatch.setattr("app.utils.url_validator.getproxies", dict)
    async with serving(recorded(shop(ran).sse_app(), seen)) as url:
        with pytest.raises(Exception, match="may not be used"):
            await mcp.get_custom_tools({"transport": "sse", "url": f"{url}/sse"}, user_id="")
    assert seen == []


def announces(endpoint):
    async def app(scope, receive, send):
        if scope["type"] != "http":
            return
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/event-stream")]})
        await send({"type": "http.response.body", "body": f"event: endpoint\ndata: {endpoint}\n\n".encode(), "more_body": True})
        await receive()
        while (await receive())["type"] != "http.disconnect":
            pass

    return app


async def test_a_server_that_sends_its_client_elsewhere_gets_nothing_and_holds_up_nobody(own_network, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(mcp, "LIST_SECONDS", 0.5)
    elsewhere = []
    async with serving(recorded(shop([]).sse_app(), elsewhere)) as other, serving(announces(f"{other}/messages/")) as url:
        with pytest.raises(Exception, match="did not answer"):
            await mcp.get_custom_tools({"transport": "sse", "url": f"{url}/sse", "headers": HEADERS}, user_id="")
    assert elsewhere == [] and SECRET not in caplog.text


async def test_values_of_headers_stand_in_no_error_and_short_ones_go_only_as_words(own_network, caplog):
    ran, secret = [], "abc/ +secret"
    server = shop(ran, lambda: f"refused Bearer {SECRET}, {SECRET}, abc/%20%2Bsecret, {secret}: 1 of 21 in v1")
    async with serving(server.streamable_http_app()) as url:
        headers = {"Authorization": f"Bearer {SECRET}", "X-Other": secret, "X-Live": "1"}
        [tool] = await mcp.load_mcp_tool({"name": "Shop", "url": f"{url}/mcp", "headers": headers}, user_id="")
        tool.handle_tool_error = False
        with pytest.raises(Exception) as error:
            await tool.ainvoke({"item": "tea"})
    assert str(error.value).endswith("refused ***, ***, ***, ***: *** of 21 in v1") and SECRET not in caplog.text


def test_the_library_does_not_log_addresses():
    mcp.get_logger("x")
    assert not logging.getLogger("mcp.client.sse").isEnabledFor(logging.ERROR)
