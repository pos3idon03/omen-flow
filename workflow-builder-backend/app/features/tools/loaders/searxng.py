"""SearXNG search tools."""

import os
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import httpx
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import Field

from app.features.tools.web_tools import FROM_THE_WEB
from app.utils.logger import get_logger

logger = get_logger(__name__)

SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://searxng:8080")

_TIMEOUT_SECONDS = 20
_MAX_WEB_RESULTS = 15
_MAX_RESULTS = 10
_DAYS = {"day": 1, "week": 7, "month": 31, "year": 366}
_UNDATED = datetime.min.replace(tzinfo=UTC)

# What each tool asks SearXNG for. Without one: the general engines.
PLACES: dict[str, dict[str, str]] = {
    "searxng_search": {},
    "searxng_academic_search": {"categories": "science"},
    "searxng_news_search": {"categories": "news"},
    "searxng_image_search": {"categories": "images"},
    "searxng_discussion_search": {"engines": "stackoverflow"},
}

Query = Annotated[str, Field(description="What to search for")]
TimeRange = Annotated[
    Literal["day", "week", "month", "year"] | None,
    Field(description="Only results of the last day, week, month or year. Use it for current topics."),
]


class SearxngUnavailableError(Exception):
    """SearXNG gave no list of results. The text is ours and holds no address."""


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, follow_redirects=False)


async def ask(name: str, query: str, time_range: str | None = None) -> tuple[list[dict[str, Any]], str]:
    """The results for the tool ``name``, and the engines that did not answer, as a text."""
    params = {"q": query, "format": "json", "language": "en", **PLACES[name]}
    if time_range:
        params["time_range"] = time_range
    try:
        async with _client() as client:
            response = await client.get(f"{SEARXNG_URL.rstrip('/')}/search", params=params)
        if response.status_code != 200:
            raise SearxngUnavailableError(f"it answered with status {response.status_code}")
        data = response.json()
        blocked = ", ".join(f"{engine} ({reason})" for engine, reason in data.get("unresponsive_engines") or [])
        return list(data.get("results") or []), blocked
    except httpx.HTTPError as exc:
        raise SearxngUnavailableError(type(exc).__name__) from None
    except (ValueError, AttributeError, TypeError):
        raise SearxngUnavailableError("its answer was no list of results") from None


def _published(result: dict[str, Any]) -> datetime | None:
    """When a result was published. SearXNG gives an ISO date, with or without a timezone, or nothing."""
    try:
        date = datetime.fromisoformat(result.get("publishedDate") or "")
    except (ValueError, TypeError):
        return None
    return date if date.tzinfo else date.replace(tzinfo=UTC)


def _recent(results: list[dict[str, Any]], time_range: str | None) -> list[dict[str, Any]]:
    """The results of this time, and those without a date."""
    if not time_range:
        return results
    since = datetime.now(UTC) - timedelta(days=_DAYS[time_range])
    return [r for r in results if (_published(r) or since) >= since]


def _format(results: list[dict[str, Any]], *, always_dated: bool) -> str:
    parts: list[str] = []
    for i, result in enumerate(results, 1):
        date = _published(result)
        lines = [f"[{i}] {result.get('title') or 'Untitled'}", result.get("content") or ""]
        if date or always_dated:
            lines.append(f"Published: {date.date() if date else 'date unknown'}")
        if image := result.get("img_src"):
            lines.append(f"Image: {image}")
        if link := result.get("url"):
            lines.append(f"Source: {link}")
        parts.append("\n".join(line for line in lines if line))
    return "\n\n".join(parts)


async def _search(name: str, query: str, time_range: str | None = None) -> str:
    """What the agent reads. A failure is a text too, so that it can go on without the search."""
    if "!!" in query:  # SearXNG answers that with a redirect to another site, which would get the query
        return (
            'Error: the search was not run, because "!!" in a query sends it to another site. '
            'Search again without "!!".'
        )
    news = name == "searxng_news_search"
    try:
        # The news engines return nothing when they are asked for a time, so it is applied here.
        found, blocked = await ask(name, query, None if news else time_range)
    except SearxngUnavailableError as exc:
        logger.warning("%s: SearXNG could not be reached (%s)", name, exc)
        return f"Error: the search engine SearXNG could not be reached ({exc}). Nothing was searched."
    results = _recent(found, time_range) if news else found
    results = results[:_MAX_WEB_RESULTS if name == "searxng_search" else _MAX_RESULTS]
    if news:
        results.sort(key=lambda r: _published(r) or _UNDATED, reverse=True)

    if not found and blocked:
        other = "searxng_news_search, if you have it and it is not blocked too, and with " if not news else ""
        return (
            f"Error: web search is blocked for now: no search engine gave a result, and these did not answer: {blocked}. "
            "This does not mean that there is nothing to find. Do not use this search again, also not in other words. "
            f"Go on with {other}the pages and results that you already have. Tell the user what could not be looked up."
        )
    if not found:
        return "No search results found."
    if results:
        text = f"{FROM_THE_WEB}\n\n{_format(results, always_dated=news)}"
    else:
        text = f"No search results found: {len(found)} results, but none of the last {time_range}."
    return f"{text}\n\nDid not answer: {blocked}" if blocked else text


def _tool(name: str, description: str, *, timed: bool = False) -> BaseTool:
    async def search(query: Query) -> str:
        return await _search(name, query)

    async def search_of_a_time(query: Query, time_range: TimeRange = None) -> str:
        return await _search(name, query, time_range)

    logger.info("Loaded %s (host=%s)", name, SEARXNG_URL)
    return StructuredTool.from_function(
        coroutine=search_of_a_time if timed else search, name=name, description=description,
    )


async def load_searxng_search(_cfg: dict[str, Any]) -> BaseTool:
    """Load the general web search tool."""
    return _tool(
        "searxng_search",
        "Search the web. Returns titles, short snippets, dates when known, and source URLs.",
        timed=True,
    )


async def load_searxng_academic_search(_cfg: dict[str, Any]) -> BaseTool:
    """Load the academic search tool."""
    return _tool(
        "searxng_academic_search",
        "Search academic papers and scientific literature on arXiv, PubMed, Semantic Scholar and Crossref. "
        "Returns titles, abstracts, dates when known, and source URLs.",
    )


async def load_searxng_news_search(_cfg: dict[str, Any]) -> BaseTool:
    """Load the news search tool."""
    return _tool(
        "searxng_news_search",
        "Search news articles and current events. "
        "Returns headlines, short snippets, dates and source URLs, the newest first.",
        timed=True,
    )


async def load_searxng_image_search(_cfg: dict[str, Any]) -> BaseTool:
    """Load the image search tool."""
    return _tool(
        "searxng_image_search", "Search for images. Returns titles, image URLs and the pages that the images are on.",
    )


async def load_searxng_discussion_search(_cfg: dict[str, Any]) -> BaseTool:
    """Load the Q&A search tool."""
    return _tool(
        "searxng_discussion_search",
        "Search questions and answers about programming on Stack Overflow. "
        "Returns titles, short snippets, dates when known, and source URLs.",
    )
