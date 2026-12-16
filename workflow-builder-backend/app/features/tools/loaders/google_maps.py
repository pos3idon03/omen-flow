"""Google Maps: Google's own MCP server, with the key that somebody saved for the tool.

Google's console calls it "Maps Experience agent tools" (mapstools.googleapis.com), before that "Maps Grounding Lite".
"""

import asyncio
import functools
import json
from typing import Any

import httpx
from langchain_core.tools import ToolException
from mcp import McpError

from app.features.tools.loaders import mcp
from app.features.tools.web_tools import FROM_THE_WEB, framed, limits
from app.utils.errors import ToolNotConfiguredError
from app.utils.logger import get_logger

logger = get_logger(__name__)

SOURCE = "google_maps_toolkit"
URL = "https://mapstools.googleapis.com/mcp"
TOOLS = frozenset({"search_places", "compute_routes", "search_along_route", "lookup_weather"})  # what Google adds later stays out

NO_KEY = "Google Maps has no key yet. Please enter a Google Maps Platform key for this tool under Tools."
REFUSED = (
    "Google Maps refused the key. Please check that the key is right and may be used from this server, and that "
    '"Maps Experience agent tools" (mapstools.googleapis.com) and billing are switched on in its Google Cloud project.'
)
WRONG_KIND = (
    "Google Maps does not take this kind of key (the new ones start with AQ.). Please make a classic API key, which "
    "starts with AIza, without a service account."
)
QUOTA = "The quota of the Google Maps key is used up. Please try again later, or raise the quota in Google Cloud."
UNREACHABLE = "Google Maps could not be reached, or it did not answer."
_NOT_ACCEPTED = "Google Maps did not accept the request."

_LISTS = ("places", "results", "routes")
# Long and of no use to a model, or links to something else than the place.
_LEFT_OUT = {"encodedPolyline", "contentToken", "photosUrl", "reviewsUrl", "writeAReviewUrl", "iconBaseUri"}
_FRAME_CHARS = 300  # kept free for the sentences around a result


def _why(status: int, text: str) -> str:
    """Our sentence for a refusal. Only for a request that was wrong is it what Google said, so that the agent can correct it."""
    low = text.lower()
    if "api keys are not supported" in low:
        return WRONG_KIND
    if status == 429 or "quota" in low or "resource_exhausted" in low:
        return QUOTA
    if status in (401, 403) or any(s in low for s in ("api key", "api_key", "permission denied", "permission_denied")):
        return REFUSED
    if status >= 500:
        return UNREACHABLE
    return f"{_NOT_ACCEPTED} {text[:1000]}"


async def _tell_refusal(response: httpx.Response) -> None:
    """The MCP library drops the body of an error, and only the body says what is wrong."""
    if response.is_error and response.request.method == "POST":
        await response.aread()
        raise ConnectionError(_why(response.status_code, response.text))


def _client(**kwargs: Any) -> httpx.AsyncClient:
    client = mcp.checked_client(**kwargs)
    client.event_hooks = {"response": [_tell_refusal]}
    return client


def _what_failed(exc: Exception) -> tuple[str, str]:
    """Our sentence, and for a wrong request also what Google said. ``tools_of`` has taken the key out."""
    said = str(exc)
    if ours := next((s for s in (WRONG_KIND, QUOTA, REFUSED, UNREACHABLE) if s in said), None):
        return ours, ""
    if _NOT_ACCEPTED not in said:
        said = _why(200, said)
        if not said.startswith(_NOT_ACCEPTED):
            return said, ""
        if not isinstance(exc, (ToolException, McpError)):  # no answer, but a connection that failed
            return UNREACHABLE, ""
    return _NOT_ACCEPTED, said.partition(_NOT_ACCEPTED)[2].strip()


def _useful(value: Any) -> Any:
    """``value`` without what is left out, and what Google wants to be shown first."""
    if isinstance(value, dict):
        kept = {k: _useful(v) for k, v in value.items() if k not in _LEFT_OUT}
        return dict(sorted(kept.items(), key=lambda item: item[0] != "attribution"))
    return [_useful(v) for v in value] if isinstance(value, list) else value


def _entries(data: dict[str, Any]) -> list[str]:
    """Each place or route, or each part of the weather, on a line with its links. A summary counts them from 0."""
    def line(name: Any, value: Any) -> str:
        return f"[{name}] {json.dumps(value, ensure_ascii=False, separators=(',', ':'))}"

    for key in _LISTS:
        if data.get(key):
            return [line(n, item) for n, item in enumerate(data[key])]
    return [line(key, value) for key, value in data.items() if key not in ("summary", *_LISTS)]


def _told(data: dict[str, Any], room: int) -> str:
    """What the agent reads: the summary, then whole entries, so that none loses the link that must be shown with it."""
    data = _useful(data)
    summary, entries = str(data.get("summary") or ""), _entries(data)
    if not entries:
        return "\n\n".join(filter(None, [summary and FROM_THE_WEB, summary and framed(summary), "Google Maps found nothing for this. Say so."]))
    room -= _FRAME_CHARS + len(FROM_THE_WEB)
    left, kept = max(room - len(summary), room // 2), []
    for entry in entries:
        if len(entry) + 1 <= left:
            kept.append(entry)
            left -= len(entry) + 1
    for_summary = max(0, room - sum(len(entry) + 1 for entry in kept))
    if len(summary) > for_summary:
        summary = f"{summary[:for_summary]} ... (cut)"
    missing = len(entries) - len(kept)
    return "\n\n".join(filter(None, [
        FROM_THE_WEB, framed("\n\n".join(filter(None, [summary, "\n".join(kept)]))),
        missing and f"({missing} more did not fit. Ask for less at once.)",
    ]))


def _structured(content: Any, artifact: Any) -> dict[str, Any]:
    """The answer as data. The adapter keeps that apart from the text, where no model sees it."""
    if artifact and isinstance(data := artifact.get("structured_content"), dict):
        return data
    text = "\n".join(block.get("text", "") for block in content if isinstance(block, dict))
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    return data if isinstance(data, dict) else {"summary": text}


def _for_agents(call: Any) -> Any:
    """A failure is a text too, so that the agent can go on without the tool."""
    @functools.wraps(call)
    async def run(*args: Any, **kwargs: Any) -> tuple[str, None]:
        try:
            content, artifact = await call(*args, **kwargs)
        except Exception as exc:
            ours, said = _what_failed(exc)
            logger.warning("Google Maps could not be used (%s): %s", type(exc).__name__, ours)
            return "\n\n".join([f"Error: {ours}", *([FROM_THE_WEB, framed(said)] if said else [])]), None
        return _told(_structured(content, artifact), limits().chars), None

    return run


def _usable(key: str | None) -> str:
    """The key as it is sent. Raises ``ToolNotConfiguredError`` for one that cannot be: no use in trying that again."""
    key = (key or "").strip()
    if not key:
        raise ToolNotConfiguredError(NO_KEY)
    if not (key.isascii() and key.isprintable()):  # no header can hold it, and the error of that would quote it
        raise ToolNotConfiguredError(REFUSED)
    return key


def has_key(cfg: dict[str, Any]) -> bool:
    """Whether the loader would find a key here that can be sent. Only the entry of the tool has one, not the environment."""
    try:
        _usable(cfg.get("api_key"))
    except ToolNotConfiguredError:
        return False
    return True


async def _connect(key: str) -> list[Any]:
    """The tools that are in ``TOOLS``, as Google's server gives them."""
    tools = await mcp.tools_of("google_maps", {
        "url": URL, "transport": "streamable_http", "headers": {"X-Goog-Api-Key": key}, "httpx_client_factory": _client,
    }, key)
    return [tool for tool in tools if tool.name in TOOLS]


async def check_key(key: str) -> None:
    """Find one place. Raises ``ConnectionError`` with our sentence: the list of tools comes without a key too, so it proves nothing."""
    key = _usable(key)
    try:
        async with asyncio.timeout(30):
            [search] = [tool for tool in await _connect(key) if tool.name == "search_places"]
            await search.coroutine(textQuery="Acropolis Museum, Athens, Greece", pageSize=1)
    except Exception as exc:
        ours, _ = _what_failed(exc)
        raise ConnectionError(UNREACHABLE if ours == _NOT_ACCEPTED else ours) from None


async def load_google_maps_toolkit(cfg: dict[str, Any]) -> list[Any] | None:
    """Load the tools of Google Maps. Raises ``ToolNotConfiguredError`` without a key that can be sent."""
    key = _usable(cfg.get("api_key"))
    try:
        tools = await mcp.load_mcp_tools_with_retry("google_maps", functools.partial(_connect, key))
    except Exception as exc:
        logger.error("Failed to load the Google Maps toolkit (%s): %s", type(exc).__name__, _what_failed(exc)[0])
        return None
    for tool in tools:
        tool.coroutine = _for_agents(tool.coroutine)
    mcp.namespace_tool_list(tools, "google_maps")
    return tools
