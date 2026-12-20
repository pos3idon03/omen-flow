"""What an agent reads after a search: how old each result is, and whether nothing was found or nobody answered."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import yaml

from app.features.tools.loaders import searxng
from app.features.tools.web_tools import FROM_THE_WEB
from app.utils.tool_outcome import is_an_error

BLOCKED = [["brave", "Suspended: too many requests"], ["mojeek", "timeout"]]


def ago(**time) -> str:
    return (datetime.now(UTC) - timedelta(**time)).isoformat()


def found(title, date=None, **more):
    return {"title": title, "url": f"https://{title}.example/", "content": f"about {title}", "publishedDate": date, **more}


@pytest.fixture
def engine(monkeypatch):
    """SearXNG. ``answer`` is what it says: a response, or an exception; ``asked`` has what it was asked."""
    class Engine:
        asked: list[dict[str, str]] = []
        answer = httpx.Response(200, json={"results": [], "unresponsive_engines": []})

        def finds(self, *results, blocked=()):
            self.answer = httpx.Response(200, json={"results": results, "unresponsive_engines": blocked})

        def __call__(self, request):
            self.asked.append(dict(request.url.params))
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

    engine = Engine()
    engine.asked = []
    monkeypatch.setattr(searxng, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(engine)))
    return engine


async def search(name="search", **args) -> str:
    tool = await getattr(searxng, f"load_searxng_{name}")({})
    return await tool.ainvoke({"query": "x", **args})


async def test_a_result_has_its_text_its_date_and_its_link(engine):
    engine.finds(found("a", "2026-12-01T08:30:00"), found("b"))
    assert await search() == (
        f"{FROM_THE_WEB}\n\n"
        "[1] a\nabout a\nPublished: 2026-12-01\nSource: https://a.example/\n\n"
        "[2] b\nabout b\nSource: https://b.example/"
    )


async def test_an_image_has_its_own_address(engine):
    engine.finds(found("a", img_src="https://a.example/a.png"))
    assert "Image: https://a.example/a.png\nSource: https://a.example/" in await search("image_search")


@pytest.mark.parametrize("name,place", [
    ("search", {}), ("academic_search", {"categories": "science"}), ("news_search", {"categories": "news"}),
    ("image_search", {"categories": "images"}), ("discussion_search", {"engines": "stackoverflow"}),
])
async def test_each_tool_asks_its_own_engines(engine, name, place):
    await search(name)
    assert engine.asked == [{"q": "x", "format": "json", "language": "en", **place}]


async def test_the_web_is_searched_for_a_time(engine):
    await search(time_range="week")
    assert engine.asked[0]["time_range"] == "week"


async def test_news_of_a_time_are_chosen_here_because_the_engines_cannot(engine):
    engine.finds(found("old", ago(days=9)), found("undated"), found("odd", "yesterday"), found("two", ago(days=2)),
                 found("one", ago(days=1)[:19]))  # without a timezone
    said = await search("news_search", time_range="week")
    assert "time_range" not in engine.asked[0] and "old" not in said
    assert [said.index(t) for t in ("] one", "] two", "] undated", "] odd")] == sorted(
        said.index(t) for t in ("] one", "] two", "] undated", "] odd"))
    assert said.count("Published: date unknown") == 2


async def test_news_without_a_time_are_all_there_newest_first(engine):
    engine.finds(found("old", ago(days=900)), found("new", ago(hours=1)))
    said = await search("news_search")
    assert said.index("] new") < said.index("] old")


async def test_only_old_news_says_so(engine):
    engine.finds(found("old", ago(days=40)))
    assert "none of the last month" in await search("news_search", time_range="month")


@pytest.mark.parametrize("name", ["academic_search", "image_search", "discussion_search"])
async def test_the_others_take_no_time(name):
    assert list((await getattr(searxng, f"load_searxng_{name}")({})).args) == ["query"]


async def test_engines_that_did_not_answer_are_named(engine):
    engine.finds(found("a"), blocked=BLOCKED)
    assert "Did not answer: brave (Suspended: too many requests), mojeek (timeout)" in await search()


async def test_nothing_found_blocked_and_down_are_told_apart(engine):
    nothing = await search()
    engine.finds(blocked=BLOCKED)
    blocked = await search()
    engine.answer = httpx.ConnectError("at http://inner:8080")
    down = await search()
    assert nothing == "No search results found."
    assert FROM_THE_WEB not in nothing + blocked + down
    assert "brave" in blocked and "No search results found" not in blocked
    assert "could not be reached" in down and "inner" not in down


@pytest.mark.parametrize("name", ["search", "news_search", "academic_search"])
async def test_a_blocked_search_says_what_to_do_instead(engine, name):
    """An agent went on with other words, round after round."""
    engine.finds(blocked=BLOCKED)
    said = await search(name)
    assert said.startswith("Error: web search is blocked for now") and is_an_error(said)
    for words in ("brave (Suspended: too many requests)", "Do not use this search again, also not in other words", "results that you already have",
                  "Tell the user what could not be looked up", "does not mean that there is nothing to find"):
        assert words in said
    assert ("searxng_news_search" in said) is (name != "news_search")


@pytest.mark.parametrize("name", ["search", "news_search"])
def test_the_manual_of_a_search_says_the_same(name):
    said = (Path(searxng.__file__).parents[1] / f"instructions/searxng_{name}.json").read_text()
    assert "do not use it again, also not in other words" in said and "When no engine answered, say" not in said


@pytest.mark.parametrize("answer", [
    httpx.Response(302, headers={"location": "https://elsewhere.example"}), httpx.Response(403, text="secret"),
    httpx.Response(200, text="<html>secret"), httpx.Response(200, json=["secret"]),
])
async def test_an_answer_that_is_none_is_no_empty_result(engine, answer):
    engine.answer = answer
    said = await search()
    assert "could not be reached" in said and "secret" not in said and len(engine.asked) == 1


ENGINES = Path(__file__).resolve().parents[4] / "searxng/settings.yml"


@pytest.mark.skipif(not ENGINES.exists(), reason="only the backend is here")
def test_the_engines_that_a_tool_names_are_those_of_the_installation():
    """SearXNG answers for an engine that it does not have with an empty list."""
    kept = yaml.safe_load(ENGINES.read_text())["use_default_settings"]["engines"]["keep_only"]
    named = {e for place in searxng.PLACES.values() if "engines" in place for e in place["engines"].split(",")}
    assert named and named <= set(kept)


@pytest.mark.parametrize("name", ["search", "news_search", "image_search"])
async def test_the_texts_name_no_engine_that_the_settings_may_change(name):
    """The texts are copied into the database, the settings are not."""
    file = Path(searxng.__file__).parents[1] / f"instructions/searxng_{name}.json"
    said = (json.dumps(json.loads(file.read_text())) + (await getattr(searxng, f"load_searxng_{name}")({})).description).lower()
    assert not [e for e in ("brave", "bing", "qwant", "yahoo", "mojeek", "duckduckgo", "google", "wikipedia") if e in said]
