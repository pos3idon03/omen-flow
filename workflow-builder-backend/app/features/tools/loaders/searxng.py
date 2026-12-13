"""SearxNG search tools."""

import os
from collections.abc import Callable
from functools import wraps
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://searxng:8080")


def _refuse_redirects(search: Callable[[str], str]) -> Callable[[str], str]:
    """``search``, but not for a query with "!!".

    SearXNG answers that with a redirect to another site, and the wrapper's
    request follows it, so the query would be sent there.
    """

    @wraps(search)
    def checked(query: str) -> str:
        if "!!" in query:
            return (
                'Error: the search was not run, because "!!" in a query sends it to another site. '
                'Search again without "!!".'
            )
        return search(query)

    return checked


def _format_searxng_results(results: list[dict[str, Any]]) -> str:
    """Format structured SearxNG results into a readable string with source links."""
    if not results:
        return "No search results found."

    if len(results) == 1 and "Result" in results[0]:
        return results[0]["Result"]

    parts: list[str] = []
    for i, r in enumerate(results, 1):
        title = r.get("title", "Untitled")
        snippet = r.get("snippet", "")
        link = r.get("link", "")
        lines = [f"[{i}] {title}"]
        if snippet:
            lines.append(snippet)
        if link:
            lines.append(f"Source: {link}")
        parts.append("\n".join(lines))

    return "\n\n".join(parts)


_SEARXNG_NUM_RESULTS = 15


async def load_searxng_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG general web search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(searx_host=SEARXNG_URL)

        def _search_with_sources(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_NUM_RESULTS)
            return _format_searxng_results(raw)

        tool = Tool(
            name="searxng_search",
            description=(
                "Search the web using SearxNG, a privacy-respecting meta-search engine. "
                "Returns results with titles, snippets, and source URLs. "
                "Input should be a search query string."
            ),
            func=_refuse_redirects(_search_with_sources),
        )
        logger.info("Loaded SearxNG search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG search tool: %s", e)
        return None


def _format_searxng_image_results(results: list[dict[str, Any]]) -> str:
    """Format SearxNG image results with image URLs and source pages."""
    if not results:
        return "No image results found."

    parts: list[str] = []
    for i, r in enumerate(results, 1):
        title = r.get("title", "Untitled")
        img_src = r.get("img_src", r.get("thumbnail", ""))
        link = r.get("link", r.get("url", ""))
        lines = [f"[{i}] {title}"]
        if img_src:
            lines.append(f"Image: {img_src}")
        if link:
            lines.append(f"Source: {link}")
        parts.append("\n".join(lines))

    return "\n\n".join(parts)


_SEARXNG_CATEGORY_NUM_RESULTS = 10


async def load_searxng_academic_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG academic/science search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(
            searx_host=SEARXNG_URL,
            categories=["science"],
        )

        def _academic_search(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_CATEGORY_NUM_RESULTS)
            return _format_searxng_results(raw)

        tool = Tool(
            name="searxng_academic_search",
            description=(
                "Search academic papers and scientific literature using SearxNG. "
                "Sources include Google Scholar, arXiv, PubMed, Semantic Scholar, and Crossref. "
                "Input should be an academic or research query string."
            ),
            func=_refuse_redirects(_academic_search),
        )
        logger.info("Loaded SearxNG academic search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG academic search tool: %s", e)
        return None


async def load_searxng_news_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG news search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(
            searx_host=SEARXNG_URL,
            categories=["news"],
        )

        def _news_search(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_CATEGORY_NUM_RESULTS)
            return _format_searxng_results(raw)

        tool = Tool(
            name="searxng_news_search",
            description=(
                "Search recent news articles and current events using SearxNG. "
                "Sources include Google News, Bing News, and DuckDuckGo. "
                "Input should be a news-related query string."
            ),
            func=_refuse_redirects(_news_search),
        )
        logger.info("Loaded SearxNG news search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG news search tool: %s", e)
        return None


async def load_searxng_image_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG image search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(
            searx_host=SEARXNG_URL,
            categories=["images"],
        )

        def _image_search(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_CATEGORY_NUM_RESULTS)
            return _format_searxng_image_results(raw)

        tool = Tool(
            name="searxng_image_search",
            description=(
                "Search for images using SearxNG across Google Images, Bing Images, "
                "and DuckDuckGo Images. Returns image URLs, titles, and source pages. "
                "Input should be a descriptive image search query string."
            ),
            func=_refuse_redirects(_image_search),
        )
        logger.info("Loaded SearxNG image search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG image search tool: %s", e)
        return None


async def load_searxng_discussion_search(_cfg: dict[str, Any]) -> Any | None:
    """Load the SearxNG discussion/Q&A search tool."""
    try:
        from langchain_community.utilities import SearxSearchWrapper
        from langchain_core.tools import Tool

        wrapper = SearxSearchWrapper(
            searx_host=SEARXNG_URL,
            engines=["reddit", "stackoverflow"],
        )

        def _discussion_search(query: str) -> str:
            raw = wrapper.results(query, num_results=_SEARXNG_CATEGORY_NUM_RESULTS)
            return _format_searxng_results(raw)

        tool = Tool(
            name="searxng_discussion_search",
            description=(
                "Search community discussions and Q&A threads using SearxNG. "
                "Sources include Reddit and StackOverflow. "
                "Input should be a question or topic for community discussion."
            ),
            func=_refuse_redirects(_discussion_search),
        )
        logger.info("Loaded SearxNG discussion search tool (host=%s)", SEARXNG_URL)
        return tool
    except Exception as e:
        logger.error("Failed to load SearxNG discussion search tool: %s", e)
        return None
