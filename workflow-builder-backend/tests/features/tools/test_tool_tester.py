"""The connection test of the built-in tools."""

import httpx
import pytest

from app.features.tools import tool_tester
from app.features.tools.loaders import crawl4ai, searxng
from app.features.tools.loaders import mcp as mcp_loader
from app.features.tools.loaders.mcp import REMOTE_MCP_SERVERS


@pytest.fixture
def connections(monkeypatch):
    """The connections that were opened. The client itself is the real class."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    opened = []

    async def get_tools(self, **_kwargs):
        opened.append(self.connections)
        return []

    monkeypatch.setattr(MultiServerMCPClient, "get_tools", get_tools)
    return opened


@pytest.mark.parametrize("key", sorted(REMOTE_MCP_SERVERS))
async def test_every_bundled_mcp_service_is_tested_with_the_internal_key(
    key, connections, monkeypatch,
):
    monkeypatch.setattr(mcp_loader, "MCP_INTERNAL_API_KEY", "internal")

    result = await tool_tester._dispatch_builtin_test(f"{key}_toolkit")

    assert result["success"], result["message"]
    assert connections[0][key]["url"] == REMOTE_MCP_SERVERS[key]
    assert connections[0][key]["headers"] == {"x-mcp-api-key": "internal"}


async def test_a_service_that_is_down_is_reported(monkeypatch):
    from langchain_mcp_adapters.client import MultiServerMCPClient

    async def refuse(self, **_kwargs):
        raise ConnectionError("refused")

    monkeypatch.setattr(MultiServerMCPClient, "get_tools", refuse)

    result = await tool_tester._dispatch_builtin_test("excel_toolkit")

    assert result["success"] is False
    assert "refused" in result["message"]


async def test_download_links_need_no_connection():
    result = await tool_tester._dispatch_builtin_test("file_download_toolkit")
    assert result["success"]


# -- tools that ask somebody else -----------------------------------------------------------------------------------------------


@pytest.fixture
def connect(fake_db):
    """The connection test of a built-in tool."""
    async def run(source):
        fake_db.seed("tools", {"id": source, "name": "x", "source_tool": source, "tool_type": "langchain"})
        return await tool_tester.test_tool_connection(source, user_id="")

    return run


@pytest.fixture
def web(monkeypatch):
    """Answers for SearXNG and Crawl4AI. ``web.answers`` is by path, ``web.asked`` has the requests."""
    class Web:
        answers: dict = {}
        asked: list = []

        def __call__(self, request):
            self.asked.append(request)
            answer = self.answers[request.url.path]
            if isinstance(answer, Exception):
                raise answer
            return answer

    web = Web()
    web.asked = []
    monkeypatch.setattr(searxng, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(web)))
    monkeypatch.setattr(
        crawl4ai, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(web), base_url="http://crawl4ai"),
    )
    return web


def finds(*results, blocked=()):
    return {"/search": httpx.Response(200, json={"results": results, "unresponsive_engines": blocked})}


RESULT = {"title": "T", "url": "https://a.example"}


@pytest.mark.parametrize("source,place", searxng.PLACES.items())
async def test_a_search_tool_is_tested_with_its_own_engines(connect, web, source, place):
    web.answers = finds(RESULT)
    result = await connect(source)
    assert result["success"] and result["details"]["result_count"] == 1
    assert place.items() <= dict(web.asked[0].url.params).items()


@pytest.mark.parametrize("answers,told", [
    (finds(blocked=[["bing news", "timeout"]]), "bing news (timeout)"), (finds(), "no results"),
    ({"/search": httpx.ConnectError("at http://inner")}, "could not be reached"),
])
async def test_a_search_that_gives_nothing_does_not_pass(connect, web, answers, told):
    web.answers = answers
    result = await connect("searxng_news_search")
    assert result["success"] is False and told in result["message"] and "inner" not in result["message"]


OK, REFUSED = httpx.Response(200, json={}), httpx.Response(401, json={})


@pytest.mark.parametrize("health,schema,told", [
    (OK, OK, None), (OK, REFUSED, "CRAWL4AI_API_TOKEN"), (httpx.Response(503), OK, "503"), (OK, httpx.Response(500), "500"),
    (httpx.ConnectError("x"), OK, "`crawl` profile"),
])
async def test_the_page_reader_must_run_and_take_the_token(connect, web, health, schema, told):
    web.answers = {"/health": health, "/schema": schema}
    result = await connect("crawl4ai")
    assert result["success"] is (told is None) and (told or "") in result["message"]
