"""Reading whole web pages with Crawl4AI, a service of the compose profile ``crawl``."""

import asyncio
import json
import os
from typing import Annotated, Any

import httpx
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import Field

from app.features.tools.web_tools import FROM_THE_WEB, framed, limits
from app.utils.logger import get_logger
from app.utils.url_validator import is_public_page

logger = get_logger(__name__)

CRAWL4AI_URL = os.environ.get("CRAWL4AI_URL") or "http://crawl4ai:11235"
MAX_PAGES = 5
MAX_PAGE_CHARS = 20_000
_MAX_ANSWER_BYTES = 5 * 1024 * 1024

_FRAME_CHARS = 400  # kept free for the note, the marks and the sentence about a cut

NOT_RUNNING = (
    "The service that reads web pages could not be reached. "
    "Whoever runs the app can start it with the `crawl` profile of Docker Compose."
)
WRONG_TOKEN = (
    "The service that reads web pages refused the app. "
    "CRAWL4AI_API_TOKEN must be the same for the backend and for Crawl4AI."
)


class ReaderUnavailableError(Exception):
    """No page can be read now. The text is ours."""


class _PageError(Exception):
    """This one page was not read. The text is ours."""


def _client() -> httpx.AsyncClient:
    token = os.environ.get("CRAWL4AI_API_TOKEN", "").strip()
    return httpx.AsyncClient(
        base_url=CRAWL4AI_URL, headers={"Authorization": f"Bearer {token}"} if token else {},
        timeout=httpx.Timeout(60, connect=5), follow_redirects=False,
    )


def _page_seconds() -> float:
    """How long one page may take: less than the agent waits for the tool, or one slow page would lose the others."""
    return max(1, min(60, limits().seconds - 5))


async def check_service() -> None:
    """Whether the service runs and takes our token. Raises ``ReaderUnavailableError``. No page is read."""
    try:
        async with _client() as client:
            health = await client.get("/health")  # needs no token
            known = await client.get("/schema")  # needs it
    except httpx.HTTPError:
        raise ReaderUnavailableError(NOT_RUNNING) from None
    if health.status_code != 200:
        raise ReaderUnavailableError(f"The service that reads web pages is not well (status {health.status_code}).")
    if known.status_code in (401, 403):
        raise ReaderUnavailableError(WRONG_TOKEN)
    if known.status_code != 200:
        raise ReaderUnavailableError(f"The token could not be checked (status {known.status_code}).")


async def _ask(client: httpx.AsyncClient, url: str) -> tuple[int, bytes]:
    """The status and the answer of the service."""
    # Counted as it comes, and not compressed: a page decides how long the answer is.
    async with client.stream(
        "POST", "/md", json={"url": url, "f": "fit"}, headers={"Accept-Encoding": "identity"},
    ) as response:
        answer = bytearray()
        if response.status_code == 200:
            async for chunk in response.aiter_bytes():
                answer += chunk
                if len(answer) > _MAX_ANSWER_BYTES:
                    raise _PageError("This page could not be read: it is too large. Try another one.")
        return response.status_code, bytes(answer)


async def _read(client: httpx.AsyncClient, url: str) -> str:
    """The text of one page, as Markdown."""
    if not await asyncio.to_thread(is_public_page, url):
        raise _PageError("This address may not be read. Only known public http and https addresses can be.")
    try:
        status, answer = await _ask(client, url)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise ReaderUnavailableError(NOT_RUNNING) from None
    if status in (401, 403):  # a page that refuses the reader is a 502
        raise ReaderUnavailableError(WRONG_TOKEN)
    if status != 200:
        raise _PageError(f"This page could not be read (status {status} of the reader). Try another one.")
    try:
        text = json.loads(answer).get("markdown")
    except (ValueError, AttributeError):
        text = None
    if not isinstance(text, str) or not text.strip():
        raise _PageError("This page could not be read: it has no text, or it lets no reader in. Try another one.")
    return text.strip()


async def _section(client: httpx.AsyncClient, number: int, url: str, limit: int) -> str:
    """What the agent reads about one page. Only a service that is down is an exception."""
    title = f"[{number}] {url[:limit]}"
    try:
        async with asyncio.timeout(_page_seconds()):
            text = await _read(client, url)
    except _PageError as exc:
        return f"{title}\n{exc}"
    except ReaderUnavailableError:
        raise
    except Exception as exc:  # whatever it is, the other pages are still read
        logger.warning("A web page could not be read: %s", type(exc).__name__)
        return f"{title}\nThis page could not be read, or not in time. Try another one."
    cut = f"\n(The page is longer: cut after {limit} characters.)" if len(text) > limit else ""
    return f"{title}\n{framed(text[:limit])}{cut}"


async def read_web_pages(
    urls: Annotated[list[str], Field(
        min_length=1, max_length=MAX_PAGES, description="The full http(s) addresses of the pages, the best ones first",
    )],
) -> str:
    """Read the whole text of 1 to 5 web pages, for example of the best links that a search gave."""
    urls = list(dict.fromkeys(url.strip() for url in urls))
    room = limits().chars // len(urls) - _FRAME_CHARS - max(map(len, urls))
    limit = max(200, min(MAX_PAGE_CHARS, room))
    async with _client() as client:
        sections = await asyncio.gather(
            *(_section(client, n, url, limit) for n, url in enumerate(urls, 1)), return_exceptions=True,
        )
    down = [s for s in sections if isinstance(s, ReaderUnavailableError)]
    if len(down) == len(sections):
        logger.warning("No web page was read: the service is not available")
        return f"Error: {down[0]}"
    return "\n\n".join([FROM_THE_WEB, *(
        f"[{n}] {url}\n{section}" if section in down else section
        for n, (url, section) in enumerate(zip(urls, sections, strict=True), 1)
    )])


async def load_crawl4ai(_cfg: dict[str, Any]) -> BaseTool:
    """Load the tool that reads web pages."""
    return StructuredTool.from_function(coroutine=read_web_pages)
