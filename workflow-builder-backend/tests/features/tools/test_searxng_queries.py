"""SearXNG sends a query with "!!" to another site, so such a query never leaves the backend."""

import httpx
import pytest

from app.features.tools.loaders import searxng

NAMES = ("search", "academic_search", "news_search", "image_search", "discussion_search")


@pytest.fixture
def sent(monkeypatch):
    queries = []

    def answer(request):
        queries.append(request.url.params["q"])
        return httpx.Response(200, json={"results": [{"title": "T", "url": "https://a.example", "content": "c"}]})

    monkeypatch.setattr(searxng, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    return queries


async def _search(name, query):
    tool = await getattr(searxng, f"load_searxng_{name}")({})
    return await tool.ainvoke(query)


@pytest.mark.parametrize("query", ["!!g secret", "secret !!w", "!! secret", "a!!b"])
@pytest.mark.parametrize("name", NAMES)
async def test_a_query_that_leads_elsewhere_is_refused(sent, name, query):
    said = await _search(name, query)
    assert sent == [] and "!!" in said and "not run" in said


@pytest.mark.parametrize("name", NAMES)
async def test_other_queries_are_searched(sent, name):
    assert "https://a.example" in await _search(name, "what! is !wp this")
    assert sent == ["what! is !wp this"]


def test_a_redirect_is_not_followed():
    assert searxng._client().follow_redirects is False
