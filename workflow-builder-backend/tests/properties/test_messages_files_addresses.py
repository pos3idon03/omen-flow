"""A long message arrives whole, a file name never leaves its folder, and no writing of a private address is let through."""

import asyncio
import html
import ipaddress
import json
import os

import httpx
import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from app.features.channels import channel_replier, slack_client
from app.utils import url_validator
from app.utils.encryption import encrypt_value
from app.utils.safe_filename import MAX_FILENAME_LENGTH, sanitize_filename, sanitize_for_mcp

# Long texts out of short pieces, so that each of them is found quickly.
pieces = st.tuples(st.sampled_from(["a", "é", "😀", "&", "<", "\n", " ", "word ", "line\n", "\r\n", " ", "**b** "]), st.integers(1, 4200))
long_texts = st.lists(pieces, max_size=4).map(lambda found: "".join(piece * count for piece, count in found))


@given(long_texts, st.sampled_from([1, 2, 3500, 4000]))
def test_the_parts_are_the_whole_text(text, limit):
    assume(len(text) <= 2000 * limit)
    parts = slack_client.split_text(text, limit)
    assert "".join(parts) == text and all(len(part) <= limit for part in parts)


def visible(text: str) -> str:
    return "".join(text.split())


def send(monkeypatch, kind: str, event: dict, text: str, refuses) -> tuple[bool, list[str]]:
    """What arrives at a service that answers as the real one does: no blank message and none that is too long."""
    arrived: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        part = json.loads(request.content)["text"]
        if refuses(part):
            return httpx.Response(200, json={"ok": False, "error": "refused", "description": "refused"})
        arrived.append(part)
        return httpx.Response(200, json={"ok": True})

    real = httpx.AsyncClient
    with monkeypatch.context() as patch:
        patch.setattr(httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(handle)))
        channel = {"id": "c-1", "config": {"bot_token": encrypt_value("123:token")}}
        return asyncio.run(channel_replier.send_channel_message(channel, kind, text, event)), arrived


@given(text=long_texts)
@example(text="x" * 3500)
@example(text="x" * 3501)
@example(text="&" * 3501)
def test_slack_gets_all_of_it(monkeypatch, text):
    ok, arrived = send(
        monkeypatch, "slack", {"slack_channel": "C1", "thread_ts": "1.2"}, text, lambda part: not part.strip() or len(part) > 4000,
    )
    assert ok and visible(html.unescape("".join(arrived))) == visible(text)


@given(text=long_texts)
@example(text="x" * 4000)
@example(text="x" * 4001)
@example(text="😀" * 2001)
@example(text="a" + "\n" * 9000 + "b")
def test_telegram_gets_all_of_it(monkeypatch, text):
    ok, arrived = send(
        monkeypatch, "telegram", {"chat_id": 7}, text,
        lambda part: not part.strip() or len(part.encode("utf-16-le")) // 2 > 4096,
    )
    assert ok and visible("".join(arrived)) == visible(text)


file_names = st.one_of(st.text(), st.lists(
    st.sampled_from(["..", ".", "/", "\\", "\0", " ", "a", "Ω" * 130, "x" * 250, ".pdf", "\n", "😀", "C:", "%2e%2e", "~"]), max_size=6,
).map("".join))


@pytest.mark.parametrize("clean", [sanitize_filename, sanitize_for_mcp])
@given(name=file_names)
@example(name="../../etc/passwd")
@example(name="..\\..\\boot.ini")
@example(name="Ω" * 200 + ".pdf")
@example(name="a." + "x" * 300)
@example(name=" . ")
@example(name=". .")
@example(name=":.:.")
def test_a_file_name_stays_in_its_folder_and_can_be_written(clean, name):
    try:
        found = clean(name)
    except ValueError:
        return
    assert os.path.dirname(os.path.normpath(os.path.join("/shared", found))) == "/shared"
    assert "\0" not in found and found.strip() and len(found.encode("utf-8", "replace")) <= MAX_FILENAME_LENGTH


private = st.one_of(
    st.sampled_from(["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "0.0.0.0/8", "224.0.0.0/4"])
    .map(ipaddress.ip_network).flatmap(lambda net: st.integers(int(net[0]), int(net[-1])).map(ipaddress.IPv4Address)),
    st.sampled_from(["::1/128", "fc00::/7", "fe80::/10", "ff00::/8", "::/128"])
    .map(ipaddress.ip_network).flatmap(lambda net: st.integers(int(net[0]), int(net[-1])).map(ipaddress.IPv6Address)),
)


def written(address) -> list[str]:
    """The ways to write it that a name server or the system understands."""
    if address.version == 6:
        return [f"[{address}]", f"[{address.exploded}]", f"[{str(address).upper()}]"]
    return [str(address), f"{address}.", f"[::ffff:{address}]", str(int(address)), hex(int(address))]


@given(address=private, user=st.sampled_from(["", "a:b@", "example.com@"]), port=st.sampled_from(["", ":80", ":11434"]))
def test_no_writing_of_a_private_address_is_let_through(monkeypatch, address, user, port):
    """Numbers and the like are no addresses until the system reads them, as ``_resolve_host`` lets it do."""
    monkeypatch.setattr(url_validator, "_resolve_host", lambda host: [str(address)])
    for host in written(address):
        assert not url_validator.is_service_url_allowed(f"http://{user}{host}{port}/v1"), host


@given(url=st.one_of(st.text(), st.text().map(lambda t: f"http://{t}"), st.text().map(lambda t: f"https://example.com{t}")))
def test_any_text_gets_an_answer(url):
    allowed = url_validator.is_service_url_allowed(url)
    assert allowed is False or url.strip().lower().startswith(("http://", "https://"))


@given(st.sampled_from(sorted(url_validator.APP_SERVICES)), st.sampled_from(["", ".", ":8000", "/x", "?a", "#a"]), st.booleans())
def test_no_writing_of_a_service_is_let_through(service, end, upper):
    host = service.upper() if upper else service
    assert not url_validator.is_service_url_allowed(f"http://{host}{end}")
