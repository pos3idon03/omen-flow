"""Slack Web API client: calls, error handling, text splitting, signatures."""

import hashlib
import hmac

import httpx
import pytest

from app.features.channels import slack_client
from app.features.channels.slack_client import (
    SlackError,
    SlackIdentity,
    auth_test,
    post_message,
    post_response,
    verify_signature,
)

TOKEN = "xoxb-SECRETTOKEN"


def sign(secret: str, timestamp: str, body: bytes) -> str:
    base = b"v0:" + timestamp.encode() + b":" + body
    return "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


def use_transport(monkeypatch, handler) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    transport = httpx.MockTransport(wrapped)
    monkeypatch.setattr(
        slack_client, "_client",
        lambda: httpx.AsyncClient(transport=transport, follow_redirects=False),
    )
    return seen


# -- signatures ------------------------------------------------------------------

def test_signature():
    sig = sign("s3cret", "1000", b"payload")
    assert verify_signature("s3cret", "1000", b"payload", sig, now=1000)
    assert not verify_signature("s3cret", "1000", b"changed", sig, now=1000)
    assert not verify_signature("s3cret", "1000", b"payload", sig, now=1301)
    assert not verify_signature("", "1000", b"payload", sig, now=1000)
    assert not verify_signature("s3cret", "abc", b"payload", sig, now=1000)


def test_signature_edges():
    sig = sign("s3cret", "1000", b"payload")
    assert verify_signature("s3cret", "1000", b"payload", sig, now=1300)
    assert not verify_signature("s3cret", "1000", b"payload", sig, now=700 - 1)
    assert not verify_signature("s3cret", "", b"payload", sig, now=1000)
    assert not verify_signature("s3cret", "1000", b"payload", "", now=1000)
    assert not verify_signature("s3cret", "1000", b"payload", "v0=zz", now=1000)
    assert not verify_signature("s3cret", "1000", b"payload", "v0=é", now=1000)
    assert not verify_signature("s3cret", "1000", b"payload", sig[3:], now=1000)
    assert not verify_signature("other", "1000", b"payload", sig, now=1000)


def test_signature_defaults_to_the_current_time():
    import time

    ts = str(int(time.time()))
    assert verify_signature("s", ts, b"b", sign("s", ts, b"b"))
    old = str(int(time.time()) - 1000)
    assert not verify_signature("s", old, b"b", sign("s", old, b"b"))


# -- auth.test -------------------------------------------------------------------

async def test_auth_test_returns_the_identity(monkeypatch):
    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, json={
        "ok": True, "user_id": "U1", "user": "omen", "team_id": "T1", "team": "Acme",
        "bot_id": "B1",
    }))
    assert await auth_test(TOKEN) == SlackIdentity("U1", "omen", "T1", "Acme")
    assert str(seen[0].url) == "https://slack.com/api/auth.test"
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"


async def test_ok_false_raises_with_the_slack_code(monkeypatch):
    use_transport(monkeypatch, lambda r: httpx.Response(200, json={"ok": False, "error": "invalid_auth"}))
    with pytest.raises(SlackError) as exc:
        await auth_test(TOKEN)
    assert exc.value.code == "invalid_auth"
    assert TOKEN not in str(exc.value)


@pytest.mark.parametrize("response, code", [
    (httpx.Response(500, text="boom"), "http_500"),
    (httpx.Response(429, headers={"Retry-After": "3"}, text=""), "rate_limited"),
    (httpx.Response(200, text="<html>nope</html>"), "invalid_response"),
    (httpx.Response(200, json=["not", "a", "dict"]), "invalid_response"),
    (httpx.Response(200, json={"ok": True, "bot_id": "B1", "user_id": "U1"}), "invalid_response"),
])
async def test_bad_replies_become_slack_errors(monkeypatch, response, code):
    use_transport(monkeypatch, lambda r: response)
    with pytest.raises(SlackError) as exc:
        await auth_test(TOKEN)
    assert exc.value.code == code


async def test_timeouts_and_transport_errors_become_slack_errors(monkeypatch):
    def timeout(request):
        raise httpx.ReadTimeout(f"timed out for {TOKEN}")

    use_transport(monkeypatch, timeout)
    with pytest.raises(SlackError) as exc:
        await auth_test(TOKEN)
    assert exc.value.code == "timeout"
    assert TOKEN not in str(exc.value) and exc.value.__cause__ is None

    def broken(request):
        raise httpx.ConnectError(f"cannot reach {TOKEN}")

    use_transport(monkeypatch, broken)
    with pytest.raises(SlackError) as exc:
        await auth_test(TOKEN)
    assert exc.value.code == "request_failed"
    assert TOKEN not in str(exc.value) and exc.value.__cause__ is None


# -- chat.postMessage ------------------------------------------------------------

async def test_post_message_sends_text_thread_and_blocks(monkeypatch):
    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, json={"ok": True}))
    blocks = [{"type": "section"}]
    await post_message(TOKEN, "C1", "hi", thread_ts="1.2", blocks=blocks)
    import json

    assert str(seen[0].url) == "https://slack.com/api/chat.postMessage"
    assert json.loads(seen[0].content) == {
        "channel": "C1", "text": "hi", "thread_ts": "1.2", "blocks": blocks,
    }


async def test_post_message_failure_raises(monkeypatch):
    use_transport(monkeypatch, lambda r: httpx.Response(200, json={"ok": False, "error": "channel_not_found"}))
    with pytest.raises(SlackError) as exc:
        await post_message(TOKEN, "C1", "hi")
    assert exc.value.code == "channel_not_found"


async def test_long_message_is_split(monkeypatch):
    import json

    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, json={"ok": True}))
    text = "x" * 8000
    await post_message(TOKEN, "C1", text, thread_ts="9.9", blocks=[{"type": "section"}])
    bodies = [json.loads(r.content) for r in seen]
    assert len(bodies) == 3
    assert "".join(b["text"] for b in bodies) == text
    assert all(len(b["text"]) <= 3500 for b in bodies)
    assert all(b["thread_ts"] == "9.9" for b in bodies)
    assert "blocks" in bodies[0] and all("blocks" not in b for b in bodies[1:])


async def test_split_prefers_line_breaks_and_loses_nothing(monkeypatch):
    import json

    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, json={"ok": True}))
    text = "\n".join(["a" * 1000, "b" * 1000, "c" * 1000, "d" * 1000, "e" * 100, "f" * 4000, "g"])
    await post_message(TOKEN, "C1", text)
    parts = [json.loads(r.content)["text"] for r in seen]
    assert "".join(parts) == text
    assert all(len(p) <= 3500 for p in parts)
    assert parts[0] == "\n".join(["a" * 1000, "b" * 1000, "c" * 1000]) + "\n"


async def test_short_message_is_one_post(monkeypatch):
    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, json={"ok": True}))
    await post_message(TOKEN, "C1", "y" * 3500)
    assert len(seen) == 1


# -- response_url ----------------------------------------------------------------

async def test_post_response_posts_to_slack(monkeypatch):
    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, text="ok"))
    await post_response("https://hooks.slack.com/actions/T1/2/abc", "done")
    assert len(seen) == 1 and seen[0].method == "POST"


@pytest.mark.parametrize("url", [
    "https://hooks.slack.com.evil.test/x",
    "https://hooks.slack.com@evil.test/x",
    "https://evil.test/https://hooks.slack.com/x",
    "http://hooks.slack.com/x",
    "https://hooks.slack.com:8443/x",
    "https://hooks.slack.com\\@evil.test/x",
    "https://hooks.slack.com",
    "",
    "file:///etc/passwd",
])
async def test_post_response_refuses_other_hosts(monkeypatch, url):
    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, text="ok"))
    with pytest.raises(SlackError) as exc:
        await post_response(url, "done")
    assert exc.value.code == "invalid_response_url"
    assert seen == []


async def test_post_response_does_not_follow_redirects(monkeypatch):
    seen = use_transport(monkeypatch, lambda r: (
        httpx.Response(302, headers={"Location": "https://evil.test/"})
        if r.url.host == "hooks.slack.com" else httpx.Response(200, text="ok")
    ))
    with pytest.raises(SlackError):
        await post_response("https://hooks.slack.com/actions/x", "done")
    assert [r.url.host for r in seen] == ["hooks.slack.com"]


def test_the_real_client_does_not_follow_redirects():
    assert slack_client._client().follow_redirects is False


# -- review fixes ----------------------------------------------------------------

@pytest.mark.parametrize("digits", [400, 5000, 13])
def test_signature_rejects_huge_timestamps_without_crashing(digits):
    assert not verify_signature("s", "9" * digits, b"b", "v0=00", now=1000)
    assert not verify_signature("s", "1" * digits, b"b", "v0=00", now=1000.0)


async def test_a_user_token_without_bot_id_is_rejected(monkeypatch):
    use_transport(monkeypatch, lambda r: httpx.Response(200, json={
        "ok": True, "user_id": "U1", "user": "al", "team_id": "T1", "team": "Acme",
    }))
    with pytest.raises(SlackError) as exc:
        await auth_test(TOKEN)
    assert exc.value.code == "not_a_bot_token"


@pytest.mark.parametrize("code, unreachable", [
    ("timeout", True), ("request_failed", True), ("rate_limited", True),
    ("http_503", True), ("invalid_response", True),
    ("invalid_auth", False), ("not_a_bot_token", False),
])
def test_unreachable_codes(code, unreachable):
    assert SlackError(code).unreachable is unreachable


async def test_malformed_token_is_a_slack_error(monkeypatch):
    with pytest.raises(SlackError):
        await auth_test("xoxb-\u00e9")
    with pytest.raises(SlackError):
        await auth_test("xoxb-a\nb")


async def test_whitespace_parts_are_never_sent(monkeypatch):
    import json

    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, json={"ok": True}))
    await post_message(TOKEN, "C1", "   \n  ")
    await post_message(TOKEN, "C1", "")
    assert seen == []
    await post_message(TOKEN, "C1", "a" * 3500 + "\n\n\n" + " " * 3500 + "b")
    parts = [json.loads(r.content)["text"] for r in seen]
    assert parts and all(p.strip() for p in parts)
    assert "".join(parts).replace(" ", "").replace("\n", "") == "a" * 3500 + "b"


async def test_blank_response_sends_nothing(monkeypatch):
    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, text="ok"))
    await post_response("https://hooks.slack.com/actions/x", "  \n")
    assert seen == []


@pytest.mark.parametrize("code", [
    "service_unavailable", "internal_error", "fatal_error", "request_timeout", "ratelimited", "rate_limited",
])
def test_slack_outage_codes_are_unreachable(code):
    assert SlackError(code).unreachable is True


async def test_blocks_without_fallback_text_are_refused(monkeypatch):
    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, json={"ok": True}))
    for text in ("", "  \n"):
        with pytest.raises(ValueError):
            await post_message(TOKEN, "C1", text, blocks=[{"type": "section"}])
    assert seen == []
