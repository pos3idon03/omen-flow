"""Minimal Slack Web API client for bot-token channels.

Every failure is raised as ``SlackError`` with a short code. The message never
contains the bot token, a signing secret or httpx exception text (httpx can
embed request details), and the original exception is not chained.
"""

import hashlib
import hmac
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.utils.config import get_env, get_slack_api_url

RESPONSE_URL_PREFIX = "https://hooks.slack.com/"
MAX_TEXT_LENGTH = 3500
SIGNATURE_MAX_AGE_SECONDS = 300
_HTTP_TIMEOUT = 10.0
_UPLOAD_TIMEOUT = 120.0


# Local codes, plus the ok:false codes Slack uses for its own outages and rate limits.
_UNREACHABLE_CODES = frozenset({
    "timeout", "request_failed", "rate_limited", "invalid_response",
    "service_unavailable", "internal_error", "fatal_error", "request_timeout", "ratelimited",
})


class SlackError(Exception):
    """A Slack call failed. ``code`` is Slack's error name or a local code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)

    @property
    def unreachable(self) -> bool:
        """True when Slack could not be reached or answered badly (retry later),
        as opposed to Slack refusing the request."""
        return self.code in _UNREACHABLE_CODES or self.code.startswith("http_")


@dataclass
class SlackIdentity:
    bot_user_id: str
    bot_name: str
    team_id: str
    team_name: str


def _client() -> httpx.AsyncClient:
    # Redirects are never followed: a redirect could carry the bearer token or
    # the message to another host.
    return httpx.AsyncClient(timeout=_HTTP_TIMEOUT, follow_redirects=False)


async def _send(url: str, *, token: str | None, timeout: float = _HTTP_TIMEOUT, **body) -> httpx.Response:
    """``body`` is ``json``, ``data`` for a form, or ``content``, as httpx names them."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with _client() as client:
            resp = await client.post(url, headers=headers, timeout=timeout, **body)
    except httpx.TimeoutException:
        raise SlackError("timeout") from None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        # ValueError covers a token that cannot go in a header (non-ASCII, newline).
        raise SlackError("request_failed") from None
    if resp.status_code == 429:
        raise SlackError("rate_limited")
    if not resp.is_success:
        raise SlackError(f"http_{resp.status_code}")
    return resp


async def _api_call(token: str, method: str, payload: dict, *, as_form: bool = False) -> dict:
    resp = await _send(f"{get_slack_api_url()}/{method}", token=token, **{"data" if as_form else "json": payload})
    try:
        body = resp.json()
    except ValueError:
        raise SlackError("invalid_response") from None
    if not isinstance(body, dict):
        raise SlackError("invalid_response")
    if not body.get("ok"):
        error = body.get("error")
        raise SlackError(error if isinstance(error, str) and error else "unknown_error")
    return body


async def auth_test(bot_token: str) -> SlackIdentity:
    body = await _api_call(bot_token, "auth.test", {})
    if not body.get("bot_id"):
        raise SlackError("not_a_bot_token")
    fields = ("user_id", "user", "team_id", "team")
    if not all(isinstance(body.get(f), str) and body[f] for f in fields):
        raise SlackError("invalid_response")
    return SlackIdentity(
        bot_user_id=body["user_id"],
        bot_name=body["user"],
        team_id=body["team_id"],
        team_name=body["team"],
    )


def split_text(text: str, limit: int = MAX_TEXT_LENGTH) -> list[str]:
    """Split ``text`` into parts of at most ``limit`` characters.

    Splits at line breaks where possible and cuts a single over-long line.
    Nothing is dropped: ``"".join(parts) == text``.
    """
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    buffer = ""
    for line in text.splitlines(keepends=True):
        if len(buffer) + len(line) <= limit:
            buffer += line
            continue
        if buffer:
            parts.append(buffer)
            buffer = ""
        while len(line) > limit:
            parts.append(line[:limit])
            line = line[limit:]
        buffer = line
    if buffer:
        parts.append(buffer)
    return parts


def _sendable_parts(text: str) -> list[str]:
    """Parts of ``text`` with something to show; a blank text gives none."""
    return [p for p in split_text(text) if p.strip()]


async def post_message(
    bot_token: str,
    channel: str,
    text: str,
    *,
    thread_ts: str | None = None,
    blocks: list[dict] | None = None,
) -> None:
    """Post ``text`` to ``channel``, in order, split over several messages if long.

    ``blocks`` are attached to the first message only and always need
    fallback ``text`` (ValueError otherwise). A blank text without blocks sends
    nothing.
    """
    if blocks and not text.strip():
        raise ValueError("blocks need fallback text")
    for index, part in enumerate(_sendable_parts(text)):
        payload: dict = {"channel": channel, "text": part}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        if blocks and index == 0:
            payload["blocks"] = blocks
        await _api_call(bot_token, "chat.postMessage", payload)


async def upload_file(bot_token: str, channel: str, name: str, data: bytes, *, thread_ts: str) -> None:
    """Show a file in a thread. The bot needs the scope ``files:write``: ``missing_scope`` without it.

    https://docs.slack.dev/messaging/working-with-files
    """
    if not data:
        raise SlackError("empty_file")
    # This method takes no JSON.
    place = await _api_call(
        bot_token, "files.getUploadURLExternal", {"filename": name, "length": len(data)}, as_form=True,
    )
    url, file_id = place.get("upload_url"), place.get("file_id")
    if not _is_slack_url(url) or not isinstance(file_id, str):
        raise SlackError("invalid_upload_url")
    await _send(url, token=None, timeout=_UPLOAD_TIMEOUT, content=data)
    await _api_call(bot_token, "files.completeUploadExternal", {
        "files": [{"id": file_id, "title": name}], "channel_id": channel, "thread_ts": thread_ts,
    })


def _is_slack_response_url(url: str) -> bool:
    """Whether Slack takes an answer to a click there."""
    if not _is_slack_url(url):
        return False
    return bool(get_env("SLACK_API_URL")) or url.startswith(RESPONSE_URL_PREFIX)


def _is_slack_url(url: object) -> bool:
    """Whether this address, which came from outside, is one of Slack's."""
    if not isinstance(url, str):
        return False
    if any(c in url for c in "\\@\r\n\t ") or any(ord(c) < 32 for c in url):
        return False
    if get_env("SLACK_API_URL"):  # a stand-in for Slack answers under its own address only
        return url.startswith(f"{get_slack_api_url()}/")
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and (parts.hostname or "").endswith(".slack.com")
            and parts.port in (None, 443)
        )
    except ValueError:
        return False


async def post_response(
    response_url: str, text: str, *, replace_original: bool = False,
) -> None:
    """Reply through a Slack ``response_url``; refuses any other host.

    Only the person who clicked sees the reply, unless ``replace_original``
    puts the text in place of the message (and its buttons) for everyone.
    """
    if not _is_slack_response_url(response_url):
        raise SlackError("invalid_response_url")
    for index, part in enumerate(_sendable_parts(text)):
        payload = {"text": part}
        if replace_original and index == 0:
            payload["replace_original"] = "true"
        await _send(response_url, token=None, json=payload)


def verify_signature(
    signing_secret: str,
    timestamp: str,
    body: bytes,
    signature: str,
    *,
    now: float | None = None,
) -> bool:
    """Check Slack's ``v0`` request signature and that it is recent."""
    if not signing_secret or not timestamp or not signature:
        return False
    if not isinstance(body, bytes):
        return False
    if len(timestamp) > 12 or not (timestamp.isascii() and timestamp.isdigit()):
        return False
    current = time.time() if now is None else now
    if abs(current - int(timestamp)) > SIGNATURE_MAX_AGE_SECONDS:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    expected = "v0=" + hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode("utf-8", "replace"))
