"""The files that an agent or a workflow makes go to the chat or thread of its answer, as real files.

Slack and Telegram are played after their documentation:
https://docs.slack.dev/messaging/working-with-files and https://core.telegram.org/bots/api#senddocument
"""

import asyncio
import json
import re
import time
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default
from types import SimpleNamespace
from urllib.parse import parse_qs, quote

import httpx
import pytest

from app.dal import local_files, storage_dal
from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.channels import answer_sender, channel_replier
from app.features.queue import worker
from app.features.workflow import answer_files, channel_liaison_flow, made_files, routing_agent, run_origin
from app.features.workflow.agent_text import AT_LIMIT, CUT_OFF, NOTHING_TO_SHOW
from app.features.workflow.answer_files import REJECTED_NOTE
from app.utils.encryption import encrypt_value
from tests.features.approvals.conftest import answer, rows, run, work  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, reached, shut_down
from tests.features.channels.test_a_bot_without_workflows_still_answers import OWNER, PAYLOADS, seed, workflows  # noqa: F401
from tests.features.workflow.test_run_origin import ASKER, PAYLOAD, REVIEWER, SENDER, steps, try_again  # noqa: F401
from tests.features.workflow.test_unfinished_runs import limited  # noqa: F401

KINDS = pytest.mark.parametrize("kind", ["telegram", "slack"])
UPLOAD = "https://files.slack.com/upload/v1/ABC"
HOUR = "works for about an hour"
BYTES = b"PK\x03\x04 the report"


def signed(path: str, token: str = "old") -> str:
    return f"https://storage.example/storage/v1/object/sign/attachments/{path}?token={token}"


def made(thread: str, name: str = "report.docx", number: int = 1) -> dict:
    path = f"agent-outputs/{thread}/document/{number:032x}_{storage_dal.stored_name(name)}"  # as storage_dal cleans it
    return {
        "original_name": name, "file_url": signed(path), "file_type": "document",
        "mime_type": "application/pdf", "storage_path": path,
    }


def form(request: httpx.Request) -> dict[str, EmailMessage]:
    head = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
    parts = BytesParser(policy=default).parsebytes(head + request.content).iter_parts()
    return {part.get_param("name", header="content-disposition"): part for part in parts}


class Outside:
    """Slack, Telegram and the storage. What each was asked is kept in ``said``, in order, as the people see it."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.said: list[tuple] = []  # (kind, place, text) or (kind, place, name, bytes)
        self.stored = BYTES
        self.size = 0  # that the storage says, when it is not that of ``stored``
        self.upload_url = UPLOAD
        self.refuses: dict[str, httpx.Response | Exception] = {}  # by the last part of the path
        self.names: dict[str, bytes] = {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        method = request.url.path.rpartition("/")[2]
        if refusal := self.refuses.get(method):
            if isinstance(refusal, Exception):
                raise refusal
            return refusal
        ok = {"ok": True}
        if method == "sendMessage":
            body = json.loads(request.content)
            self.said.append((body["chat_id"], body["text"]))
        elif method == "sendDocument":
            parts = form(request)
            file = parts["document"]
            assert parts["reply_to_message_id"].get_content().strip() == "7", "so that it lands in the topic of the message"
            self.said.append((parts["chat_id"].get_content().strip(), file.get_filename(), file.get_payload(decode=True)))
        elif method == "chat.postMessage":
            body = json.loads(request.content)
            self.said.append(((body["channel"], body["thread_ts"]), body["text"]))
        elif method == "files.getUploadURLExternal":
            assert request.headers["content-type"] == "application/x-www-form-urlencoded"
            asked = {k: v for k, [v] in parse_qs(request.content.decode(), strict_parsing=True).items()}
            assert int(asked["length"]) >= 1
            ok |= {"upload_url": self.upload_url, "file_id": "F1"}
            self.length = int(asked["length"])
        elif str(request.url) == UPLOAD:
            assert len(request.content) == self.length
            self.names["F1"] = request.content
            return httpx.Response(200, text=f"OK - {self.length}")
        elif method == "files.completeUploadExternal":
            body = json.loads(request.content)
            [file] = body["files"]
            self.said.append(((body["channel_id"], body["thread_ts"]), file["title"], self.names.pop(file["id"])))
        else:
            raise AssertionError(f"nobody answers {request.url}")
        return httpx.Response(200, json=ok)

    def asked(self, method: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith(method)]


@pytest.fixture
def outside(monkeypatch) -> Outside:
    it = Outside()

    class Client(httpx.AsyncClient):
        def __init__(self, **options) -> None:
            super().__init__(**{**options, "transport": httpx.MockTransport(it.handle)})

    async def download(path: str) -> bytes:
        if isinstance(it.stored, Exception):
            raise it.stored
        return it.stored

    async def sign(path: str, expiry: int = 0) -> str:
        return signed(path, "fresh")

    async def size_of(path: str) -> int:
        return it.size or len(await download(path))

    monkeypatch.setattr(channel_replier.httpx, "AsyncClient", Client)
    monkeypatch.setattr(storage_dal, "download_file", download)
    monkeypatch.setattr(storage_dal, "get_signed_url", sign)
    monkeypatch.setattr(storage_dal, "size_of", size_of)
    return it


def place(kind: str, payload: dict | None = None):
    payload = payload or PAYLOADS[kind]
    return payload["chat_id"] if kind == "telegram" else (payload["slack_channel"], payload["thread_ts"])


@pytest.fixture
def bot(fake_db, outside, assistant, workflows):  # noqa: F811
    """A bot that the General Assistant answers for."""
    def connect(kind: str, owner: str | None = OWNER) -> None:
        seed(fake_db, kind, owner=owner)
        fake_db.rows("trigger_channels")[-1]["config"]["bot_token"] = encrypt_value("123:abc" if kind == "telegram" else "xoxb-1")

    return connect


def thread(kind: str, payload: dict | None = None) -> str:
    return routing_agent.channel_thread_id(
        f"chan-{kind}", channel_replier.extract_sender_key(kind, payload or PAYLOADS[kind]),
    )


async def hears(kind: str, payload: dict | None = None) -> str:
    out = await routing_agent.route_incoming_message(
        f"chan-{kind}", kind, "a report please", {}, {**(payload or PAYLOADS[kind]), "text": "a report please"},
    )
    return out["status"]


def answers(assistant, kind: str, text: str = "Here it is.", payload: dict | None = None, **more) -> None:
    assistant.ends = [{"type": "done", "response": text, "attachments": [made(thread(kind, payload))], **more}]


FORMS = [
    '[s]({url} "Salaries")', "![s]({url} 'a')", "[s](<{url}>)", "[s]( {url} )", "[a [b [c]]]({url})", "![a [b [c]]]({url})",
    f"[{'x' * 301}]({{url}})", "[two\nlines]({url})", "[two\nlines]({url} \"T\")", "**{url}**", "`{url}`", "<{url}>",
    '<a href="{url}">x</a>', "[r]: {url}", '[ok](https://a.b "{url}")', "[ok](https://a.b/{url})", "[ok](https://a.b/?to={url})", "(see {url})", "{url}, {url}.",
    "[s]({url}\n'T')",
]
CHANGED = {  # how an address may be written that a person can still open
    "upper case": lambda url: url.replace("https", "HTTPS"),
    "no scheme": lambda url: url.removeprefix("https://"),
    "no host": lambda url: url.removeprefix("https://storage.example"),
    "escaped name": lambda url: url.replace("_", r"\_").replace(".", r"\."),
    "escaped colon": lambda url: url.replace(":", r"\:"),
    "backslashes": lambda url: url.replace("/", "\\"),
    "entities": lambda url: url.replace("/", "&#47;").replace(":", "&colon;").replace("_", "&#x5f;"),
    "entities with zeros": lambda url: url.replace("/", f"&#{'0' * 5000}47;"),
    "encoded": lambda url: "https://a.b/?to=" + quote(url, safe=""),
    "encoded twice": lambda url: "https://a.b/?to=" + quote(quote(url, safe=""), safe=""),
    "zero-width": lambda url: url.replace("_", "\u200b_").replace("agent", "ag\u2060ent").replace("0001", "00\ufeff01"),
    "dots": lambda url: url.replace("/document/", "/x/.././/document/"),
    "line break before the random part": lambda url: url.replace("/document/", "/document/\n"),
    "line break in the name": lambda url: re.sub(r"(_.)", r"\1\n", url),
    "line break before the token": lambda url: url.replace("?", "\n?"),
}


def written(form: str, url: str) -> str:
    return CHANGED[form](url) if form in CHANGED else form.replace("{url}", url)




# -- the General Assistant -----------------------------------------------------------------------------------------------

@KINDS
@pytest.mark.parametrize("owner", [OWNER, None], ids=["personal", "shared"])
async def test_the_file_follows_the_answer_in_the_same_place(bot, assistant, outside, kind, owner):
    bot(kind, owner)
    answers(assistant, kind)
    assert await hears(kind) == "general_assistant"
    assert outside.said == [(place(kind), "Here it is."), (place(kind), "report.docx", BYTES)]


@pytest.mark.parametrize("kind,payload", [
    ("telegram", {"chat_id": "-500", "chat_type": "supergroup", "from_id": "42", "message_id": "7"}),
    ("slack", {"slack_channel": "CTEAM", "thread_ts": "3.0", "ts": "3.1", "slack_user_id": "U9"}),
])
async def test_in_a_group_the_file_goes_only_where_the_answer_goes(bot, assistant, outside, kind, payload):
    bot(kind, None)
    answers(assistant, kind, payload=payload)
    await hears(kind, payload)
    assert [said[0] for said in outside.said] == [place(kind, payload)] * 2


async def test_a_name_in_greek_stays_as_it_is(bot, assistant, outside):
    bot("telegram")
    answers(assistant, "telegram")
    assistant.ends[0]["attachments"][0]["original_name"] = "Έκθεση 1.docx"
    await hears("telegram")
    assert "Έκθεση 1.docx".encode() in outside.requests[-1].content


async def test_slack_gets_no_token_at_the_address_of_the_upload(bot, assistant, outside):
    bot("slack")
    answers(assistant, "slack")
    await hears("slack")
    [upload] = [r for r in outside.requests if str(r.url) == UPLOAD]
    assert "authorization" not in upload.headers and "xoxb" not in str(upload.headers)
    assert outside.asked("getUploadURLExternal")[0].headers["authorization"] == "Bearer xoxb-1"


@pytest.mark.parametrize("url", [
    "https://evil.example/upload", "http://files.slack.com/upload", "https://files.slack.com.evil.example/u",
    "https://files.slack.com@evil.example/u", "https://evilslack.com/u", "https://files.slack.com:8443/u", "", None, 5,
])
async def test_an_upload_to_another_host_is_refused(bot, assistant, outside, url):
    bot("slack")
    outside.upload_url = url
    answers(assistant, "slack")
    await hears("slack")
    assert all(r.url.host == "slack.com" for r in outside.requests)
    [_, (where, text)] = outside.said
    assert where == place("slack") and "report.docx" in text and HOUR in text


async def test_an_upload_follows_no_redirect(bot, assistant, outside):
    bot("slack")
    outside.refuses["ABC"] = httpx.Response(302, headers={"location": "https://evil.example/"})
    answers(assistant, "slack")
    await hears("slack")
    assert "evil.example" not in {r.url.host for r in outside.requests} and HOUR in outside.said[-1][1]


REFUSALS = {
    "no scope": ("slack", "files.getUploadURLExternal", httpx.Response(200, json={"ok": False, "error": "missing_scope"})),
    "the type": ("slack", "files.completeUploadExternal", httpx.Response(200, json={"ok": False, "error": "file_type_not_allowed"})),
    "Slack is away": ("slack", "ABC", httpx.ConnectError("secret detail")),
    "Telegram says no": ("telegram", "sendDocument", httpx.Response(400, json={"ok": False, "description": "Bad Request"})),
    "no JSON": ("telegram", "sendDocument", httpx.Response(413, text="<html>")),
    "Telegram is away": ("telegram", "sendDocument", httpx.ReadTimeout("secret detail")),
}


@pytest.mark.parametrize("kind,method,refusal", REFUSALS.values(), ids=REFUSALS)
async def test_a_file_that_is_refused_becomes_a_fresh_link(bot, assistant, outside, caplog, kind, method, refusal):
    bot(kind)
    outside.refuses[method] = refusal
    answers(assistant, kind)
    assert await hears(kind) == "general_assistant"
    [(_, text), (where, link)] = outside.said
    assert text == "Here it is." and where == place(kind)
    path = made(thread(kind))["storage_path"]
    assert "report.docx" in link and HOUR in link and signed(path, "fresh") in link
    for secret in ("report.docx", "storage.example", "xoxb", "123:abc", "secret detail", "files.slack.com"):
        assert secret not in caplog.text


@KINDS
async def test_a_file_that_is_too_large_is_not_read_and_becomes_a_link(bot, assistant, outside, monkeypatch, kind):
    async def never(path: str) -> bytes:
        raise AssertionError("it was read")

    monkeypatch.setattr(storage_dal, "download_file", never)
    outside.size = 50_000_001
    bot(kind)
    answers(assistant, kind)
    await hears(kind)
    assert [text for _, text in outside.said][0] == "Here it is." and HOUR in outside.said[-1][1]


async def test_only_two_files_are_in_memory_at_once(outside, telegram_channel, monkeypatch):
    now, most = 0, 0

    async def download(path: str) -> bytes:
        nonlocal now, most
        now, most = now + 1, max(most, now + 1)
        await asyncio.sleep(0.01)
        now -= 1
        return BYTES

    monkeypatch.setattr(storage_dal, "download_file", download)
    monkeypatch.setattr(answer_sender, "_at_work", asyncio.Semaphore(2))
    await asyncio.gather(*(
        answer_sender.send_answer(telegram_channel, "telegram", "x", PAYLOADS["telegram"], [made("t")], "t") for _ in range(6)
    ))
    assert most == 2 and len(outside.asked("sendDocument")) == 6


async def test_more_files_than_ten_come_as_links_in_one_message(bot, assistant, outside):
    bot("telegram")
    at = thread("telegram")
    assistant.ends = [{"type": "done", "response": "Many.", "attachments": [made(at, f"r{n}.docx", n) for n in range(12)]}]
    await hears("telegram")
    assert len(outside.asked("sendDocument")) == 10 and len(outside.said) == 12
    last = outside.said[-1][1]
    assert HOUR.replace("works", "work") in last and all(signed(made(at, f"r{n}.docx", n)["storage_path"], "fresh") in last for n in (10, 11))


@KINDS
async def test_a_file_that_the_storage_does_not_give_is_told(bot, assistant, outside, caplog, kind):
    bot(kind)
    outside.stored = OSError("secret detail")
    answers(assistant, kind)
    assert await hears(kind) == "general_assistant"
    [(_, text), (_, note)] = outside.said
    assert text == "Here it is." and "report.docx" in note and "https://" not in note
    assert "secret detail" not in caplog.text


async def test_without_a_link_the_sender_still_hears_of_the_file(bot, assistant, outside, monkeypatch):
    async def no_link(*_):
        raise RuntimeError("down")

    bot("slack")
    monkeypatch.setattr(storage_dal, "get_signed_url", no_link)
    outside.refuses["files.getUploadURLExternal"] = REFUSALS["no scope"][2]
    answers(assistant, "slack")
    await hears("slack")
    assert "report.docx" in outside.said[-1][1] and "https://" not in outside.said[-1][1]


async def test_a_file_of_another_conversation_is_not_sent(bot, assistant, outside):
    bot("telegram")
    assistant.ends = [{"type": "done", "response": "Here.", "attachments": [
        made("t-of-somebody"), {**made("x"), "storage_path": "people/bob/a.pdf"},
        {**made("x"), "storage_path": f"agent-outputs/{thread('telegram')}/../t-of-somebody/a.pdf"},
    ]}]
    await hears("telegram")
    assert outside.said == [(place("telegram"), "Here.")]


@pytest.mark.parametrize("text,told", [
    ("Done.\n\n[report.docx]({url})", ["Done."]),
    ("Done.\n- [report.docx]({url})\nBye.", ["Done.\nBye."]),
    ("Get [the report]({url}) now.", ["Get the report now."]),
    ("Get {url} now.", ["Get report.docx now."]),
    ("[report.docx]({url})", []),
    ("See [the docs](https://docs.example/a?token=1).", ["See [the docs](https://docs.example/a?token=1)."]),
    ("Get [report [final].docx]({url}) now.", ["Get report [final].docx now."]),
    ("Get [a [b [c]]]({url}) now.", ["Get [a [b [c]]] now."]),
    ("Get [two\nlines]({url}) now.", ["Get [two\nlines] now."]),
    ("Get [it]({url} \"Title\") now.", ["Get it now."]),
    ("Get [it](<{url}>) now.", ["Get it now."]),
    ("Get **{url}** or `{url}` now.", ["Get **report.docx** or `report.docx` now."]),
    ("Here.\n\n![Generated Image]({url})\n\nGenerated Image URL: {url}", ["Here."]),
    ("Look: ![x]({url}) nice.", ["Look:  nice."]),
])
async def test_the_link_is_not_repeated_beside_the_file(bot, assistant, outside, text, told):
    bot("telegram")
    url = made(thread("telegram"))["file_url"]
    answers(assistant, "telegram", text.format(url=url))
    await hears("telegram")
    assert [said[1] for said in outside.said] == [*(line.replace("{url}", url) for line in told), "report.docx"]


async def test_a_file_that_only_the_text_links_to_is_sent_too(bot, assistant, outside):
    """A workflow leaves a file of the sandbox out of its files when its answer has the link."""
    bot("telegram")
    mine, other = made(thread("telegram")), made("t-of-somebody", number=5)
    assistant.ends = [{"type": "done", "response": f"[Get it]({mine['file_url']}) or [b]({other['file_url']})"}]
    await hears("telegram")
    assert outside.said == [
        (place("telegram"), f"Get it or [b]({other['file_url']})"), (place("telegram"), "report.docx", BYTES),
    ]


async def test_other_links_stay_as_they_are(bot, assistant, outside):
    bot("telegram")
    text = '[a [b [c]]](https://a.b/c "T") ![x](https://e.f/g.png)\n\n\n\n[two\nlines](https://a.b/(c)) <https://a.b> **https://a.b/c**'
    text += "\n`a\\_b %20 &amp; \u200b` storage.example/x?token=1\r\n\t```py\nx = f'{y}'  # https\\://a.b\n```\u00a0" + "0f" * 16 + " "
    assistant.ends = [{"type": "done", "response": text}]
    await hears("telegram")
    assert [said[1] for said in outside.said] == [text]


@pytest.mark.parametrize("name,has_link", [("[REDACTED_EMAIL].xlsx", False), ("ann@example.com.xlsx", True)])
async def test_the_assistant_gives_no_link_that_says_what_its_guard_has_taken_out(bot, assistant, outside, name, has_link):
    bot("slack")
    outside.refuses["files.getUploadURLExternal"] = REFUSALS["no scope"][2]
    file = {**made(thread("slack"), "ann@example.com.xlsx"), "original_name": name}  # as ``to_deliver`` gives it
    assistant.ends = [{"type": "done", "response": "Here.", "attachments": [file]}]
    await hears("slack")
    assert ("https://" in outside.said[-1][1]) is has_link and name in outside.said[-1][1]


def guarded_assistant(fake_db, strategy: str) -> None:
    [row] = [row for row in fake_db.rows("standalone_agents") if row["id"] == GENERAL_AGENT_ID]
    row["config"] = {**(row.get("config") or {}), "pii_guard_config": {
        "enabled": True, "pii_types": ["ssn"], "apply_to_output": True, "strategy": strategy,
    }}


@KINDS
async def test_a_file_whose_name_the_guard_of_the_assistant_blocks_is_neither_sent_nor_linked(
    bot, assistant, outside, fake_db, kind,
):
    """``to_deliver`` has left it out, but the answer links to it."""
    bot(kind)
    guarded_assistant(fake_db, "block")
    bad, good = made(thread(kind), "123-45-6789.xlsx"), made(thread(kind), "plan.docx")
    assert await made_files.to_deliver(GENERAL_AGENT_ID, thread(kind), [bad]) == []
    text = f"[Pay]({bad['file_url']}) and [plan]({good['file_url']})"
    assistant.ends = [{"type": "done", "response": text}]
    await hears(kind)
    assert [said[1] for said in outside.said] == ["Pay and plan", "plan.docx"]


@pytest.mark.parametrize("strategy", ["block", "redact"])
@pytest.mark.parametrize("form", [*FORMS, *CHANGED])
async def test_the_guard_of_the_assistant_sees_every_form_of_a_link(bot, assistant, outside, fake_db, form, strategy):
    bot("telegram")
    guarded_assistant(fake_db, strategy)
    url = made(thread("telegram"), "123-45-6789.xlsx")["file_url"]
    assistant.ends = [{"type": "done", "response": f"Look: {written(form, url)}"}]
    await hears("telegram")
    assert outside.said[0][1].startswith("Look:")
    assert "6789" not in str(outside.said) and "token" not in str(outside.said)
    assert [said[2:] for said in outside.said[1:]] == ([(BYTES,)] if strategy == "redact" else [])


@KINDS
@pytest.mark.parametrize("uploads", [True, False])
async def test_one_whose_name_it_redacts_goes_out_without_that_name(bot, assistant, outside, fake_db, kind, uploads):
    bot(kind)
    guarded_assistant(fake_db, "redact")
    if not uploads:
        outside.refuses["sendDocument" if kind == "telegram" else "files.getUploadURLExternal"] = REFUSALS["no scope"][2]
    assistant.ends = [{"type": "done", "response": f"See {made(thread(kind), '123-45-6789.xlsx')['file_url']}"}]
    await hears(kind)
    assert "6789" not in str(outside.said) and "https://" not in str(outside.said) and len(outside.said) == 2
    assert (outside.said[-1][2:] == (BYTES,)) is uploads


async def test_when_the_guard_of_the_assistant_is_not_known_no_linked_file_goes_out(bot, assistant, outside, monkeypatch):
    bot("telegram")
    monkeypatch.setattr(answer_files.agent_dal, "get_agent", down)
    assistant.ends = [{"type": "done", "response": f"Get [it]({made(thread('telegram'))['file_url']})"}]
    await hears("telegram")
    assert [said[1] for said in outside.said] == [f"Get it\n\n{answer_files.NOT_CHECKED_NOTE}"]


async def test_two_images_with_one_name_both_come_and_can_be_told_apart(bot, assistant, outside):
    bot("telegram")
    one, two = (signed(f"agent-outputs/{thread('telegram')}/image/{n:032x}_generated_image.png") for n in (1, 2))
    assistant.ends = [{"type": "done", "response": f"Logo: {one}\nBanner: [banner]({two})"}]
    await hears("telegram")
    assert [said[1] for said in outside.said] == [
        "Logo: generated_image.png\nBanner: banner", "generated_image.png", "generated_image (2).png",
    ]


async def test_a_file_that_was_linked_again_comes_once(bot, assistant, outside):
    bot("telegram")
    old, new = made(thread("telegram"), number=1), made(thread("telegram"), number=2)
    assistant.ends = [{"type": "done", "response": f"[report.docx]({old['file_url']})", "attachments": [new]}]
    await hears("telegram")
    assert [said[1] for said in outside.said] == ["report.docx"]


async def test_when_the_files_cannot_be_prepared_the_text_goes_out_as_it_is(bot, assistant, outside, monkeypatch):
    def broken(*_):
        raise RuntimeError("secret detail")

    bot("telegram")
    monkeypatch.setattr(answer_sender, "_by_file", broken)
    answers(assistant, "telegram")
    assert await hears("telegram") == "general_assistant"
    assert [said[1] for said in outside.said] == ["Here it is."]


@pytest.mark.parametrize("form", [*FORMS, *CHANGED])
async def test_not_even_then_does_a_link_go_out_that_is_held_back(outside, telegram_channel, monkeypatch, form):
    monkeypatch.setattr(answer_sender, "_by_file", lambda files: 1 / 0)
    file = made("t")
    text, held = f"Get {written(form, file['file_url'])} now", answer_sender.marks_of(file["storage_path"])
    assert await answer_sender.send_answer(telegram_channel, "telegram", text, PAYLOADS["telegram"], [], "t", held=held)
    [(_, said)] = outside.said
    assert said.startswith("Get ") and said.endswith(" now") and "report" not in said and "token" not in said


# -- a worker that stops -------------------------------------------------------------------------------------------------

async def trigger(job_try: int = 1) -> dict:
    return await worker.run_routed_trigger(
        {"job_id": "job-1", "job_try": job_try}, "chan-telegram", "telegram", "a report please", {}, PAYLOADS["telegram"],
    )


async def test_a_worker_that_stops_among_the_files_says_only_that_some_may_be_missing(bot, assistant, outside, monkeypatch):
    bot("telegram")
    answers(assistant, "telegram")
    gate = Gate()

    async def hangs(path: str) -> bytes:
        await gate()

    monkeypatch.setattr(storage_dal, "download_file", hangs)
    task = asyncio.create_task(trigger())
    await reached(gate)
    await shut_down(task)
    for job_try in (2, 3):
        await trigger(job_try)
    assert [said[1] for said in outside.said] == ["Here it is.", answer_sender.MAY_BE_MISSING_MESSAGE]


async def test_a_worker_that_stops_after_an_answer_without_files_says_nothing(bot, assistant, outside, monkeypatch):
    bot("telegram")
    assistant.ends = [{"type": "done", "response": "At nine."}]
    gate, send = Gate(), answer_sender.send_answer

    async def then_hangs(*args, **more):
        await send(*args, **more)
        await gate()

    monkeypatch.setattr(answer_sender, "send_answer", then_hangs)
    task = asyncio.create_task(trigger())
    await reached(gate)
    await shut_down(task)
    await trigger(2)
    assert [said[1] for said in outside.said] == ["At nine."]


async def test_a_retry_after_all_files_were_sent_says_nothing(bot, assistant, outside):
    bot("telegram")
    answers(assistant, "telegram")
    await trigger()
    await trigger(2)
    assert [said[1] for said in outside.said] == ["Here it is.", "report.docx"]


async def test_an_answer_that_was_cut_off_brings_its_files(bot, assistant, outside):
    bot("telegram")
    answers(assistant, "telegram", "Half", unfinished=CUT_OFF)
    await hears("telegram")
    assert [said[1] for said in outside.said] == ["Half\n\n(This answer was cut off before its end.)", "report.docx"]


def keeps(fake_db, thread_id: str, *turns: tuple[str, list]) -> None:
    """The chat has these messages, as the real agent stores them."""
    for number, (role, files) in enumerate(turns):
        fake_db.seed("agent_chat_history", {
            "id": f"m-{number}", "agent_id": GENERAL_AGENT_ID, "thread_id": thread_id, "role": role, "content": "x",
            "attachments": files, "created_at": f"2026-01-01T00:00:{number:02}+00:00",
        })


@pytest.mark.parametrize("end", ["error", "terminated"])
async def test_a_run_that_breaks_off_brings_what_it_made_and_nothing_older(bot, assistant, outside, fake_db, monkeypatch, end):
    bot("telegram")
    at = thread("telegram")
    keeps(fake_db, at, ("user", []), ("assistant", [made(at, "old.docx", 1)]))
    assistant.ends = [{"type": end, "message": "no", "reason": "idle"}]
    await hears("telegram")  # it failed before it took the message
    assert len(outside.said) == 1
    real = assistant.__call__

    async def works(**kwargs):
        keeps(fake_db, at, ("user", []), ("assistant", [made(at, "new.docx", 2)]))
        for row, second in zip(fake_db.rows("agent_chat_history")[-2:], (30, 31)):
            row["created_at"] = f"2026-01-01T00:00:{second}+00:00"
        async for event in real(**kwargs):
            yield event

    monkeypatch.setattr(routing_agent.agent_tester, "run_standalone_agent_stream", works)
    await hears("telegram")
    assert [said[1] for said in outside.said][2:] == ["new.docx"]


async def test_a_question_that_nobody_can_answer_here_brings_what_was_made_before_it(bot, assistant, outside, monkeypatch):
    async def before(thread_id: str) -> list:
        return [made(thread_id)]

    bot("slack")
    monkeypatch.setattr(made_files, "before_the_question", before)
    assistant.ends = [{"type": "interrupt", "interrupt_type": "guard"}]
    assert await hears("slack") == "general_assistant_interrupted"
    assert [said[1:] for said in outside.said] == [(routing_agent.APPROVAL_MESSAGE,), ("report.docx", BYTES)]


# -- workflows -----------------------------------------------------------------------------------------------------------

CHANNELS = {
    "telegram": ("chan-tg-1", "1001", {"chat_id": "1001", "chat_type": "private", "message_id": "7"}),
    "slack": ("chan-sl-1", SENDER, PAYLOAD),
}


@pytest.fixture
def start(steps, slack_channel, telegram_channel, outside):  # noqa: F811
    async def go(kind: str, *plan: str, makes=lambda thread_id: [made(thread_id)]) -> dict:
        steps.plan = list(plan)
        steps.makes = makes
        channel_id, sender, payload = CHANNELS[kind]
        channel = {"telegram": telegram_channel, "slack": slack_channel}[kind]
        return await channel_liaison_flow._execute_selected(
            channel, channel_id, kind, sender, "wf-1", payload, None,
        )

    return go


def told(outside: Outside) -> list[tuple]:
    return [said[1:] for said in outside.said if said[1] != run_origin.WAITS_MESSAGE]


RESULT = [("Memo ready",), ("report.docx", BYTES)]


@KINDS
async def test_the_result_of_a_workflow_brings_its_files(start, outside, kind):
    await start(kind)
    assert told(outside) == RESULT
    assert {said[0] for said in outside.said} == {place(kind, CHANNELS[kind][2])}


@KINDS
async def test_after_an_approval_they_come_once_also_when_the_job_is_repeated(
    start, outside, answer, fake_redis, kind,  # noqa: F811
):
    await start(kind, REVIEWER)
    assert told(outside) == []
    await answer()
    await try_again(fake_redis)
    assert told(outside) == RESULT


@pytest.mark.parametrize("reply,text,also", [
    ("Memo ready", "Memo ready", False),
    ("Memo ready, from draft.docx.", "Memo ready, from draft.docx.", True),
    ("Memo ready, not from mydraft.docx", "Memo ready, not from mydraft.docx", False),
    ("Memo ready: [the draft]({url})", "Memo ready: the draft", True),
], ids=["not named", "named", "another name", "linked"])
async def test_of_the_steps_before_only_what_the_answer_names_or_links_to(start, steps, outside, answer, reply, text, also):  # noqa: F811
    def draft(thread_id: str) -> list:
        file = made(thread_id, "draft.docx", 2)
        steps.reply = reply.replace("{url}", file["file_url"])
        return [file]

    steps.makes_first = draft
    await start("slack", REVIEWER)
    await answer()
    assert told(outside) == [(text,), *([("draft.docx", BYTES)] if also else []), RESULT[1]]


async def test_the_answer_of_a_step_before_the_approval_brings_the_files_of_that_step(start, steps, outside, answer):  # noqa: F811
    """After the approval no step says anything more."""
    steps.makes_first = lambda thread_id: [made(thread_id, "draft.docx", 2)]
    steps.reply = ""
    await start("slack", REVIEWER)
    steps.makes = lambda thread_id: []
    await answer()
    assert told(outside) == [("Draft ready",), ("draft.docx", BYTES)]


async def test_a_step_that_gives_the_answer_and_makes_none_says_nothing_of_the_earlier_ones(start, steps, outside):  # noqa: F811
    """As "write the report, then mail it"."""
    steps.makes_first = lambda thread_id: [made(thread_id, "draft.docx", 2)]
    await start("slack", makes=lambda thread_id: [])
    assert told(outside) == [("Memo ready",)]


@pytest.mark.parametrize("folder,name,count", [("sandbox", "chart.png", 1), ("image", "generated_image.png", 3)])
async def test_a_file_that_the_sandbox_exports_again_comes_once(start, outside, monkeypatch, folder, name, count):
    def three(thread_id: str) -> list:
        paths = [f"agent-outputs/{thread_id}/{folder}/{n:032x}_{name}" for n in (1, 2, 3)]
        return [{"original_name": name, "file_url": signed(path)} for path in paths]

    read = []

    async def download(path: str) -> bytes:
        read.append(path)
        return BYTES

    monkeypatch.setattr(storage_dal, "download_file", download)
    await start("slack", makes=three)
    assert len(told(outside)) == 1 + count and f"{3:032x}" in read[-1]


@pytest.mark.parametrize("name,first,reply", [
    ("data", "Draft ready", "All data is in."),
    ("hr.xlsx", "Draft ready", "Draft ready\nThe memo."),
    ("hr.xlsx", "Done.", "Done."),
], ids=["a name without an ending", "how another begins", "the same text"])
async def test_a_file_of_an_earlier_step_is_not_sent_by_accident(start, steps, outside, name, first, reply):  # noqa: F811
    steps.makes_first, steps.says_first, steps.reply = (lambda thread_id: [made(thread_id, name, 2)]), first, reply
    await start("slack", makes=lambda thread_id: [])
    assert told(outside) == [(reply,)]


async def test_with_nothing_made_and_nothing_linked_nobody_asks_for_the_approvals(start, outside, monkeypatch):
    async def never(thread_id: str):
        raise AssertionError("it was asked")

    monkeypatch.setattr(answer_files.approval_dal, "list_on_thread", never)
    await start("slack", makes=lambda thread_id: [])
    assert told(outside) == RESULT[:1]


# -- an answer that no step has written that makes files ------------------------------------------------------------------

def early(thread_id: str) -> list:
    return [made(thread_id, "a.docx", 2), made(thread_id, "b.docx", 3)]


@pytest.fixture(params=["_final_response", "Boss", "Format"])
def writer(request, steps, fake_db):  # noqa: F811
    """The final response node, a supervisor that ends the run itself, or a transformer."""
    steps.writer = request.param
    for kind, name in (("supervisor", "Boss"), ("transformer", "Format"), ("agent", "write"), ("agent", "first")):
        fake_db.seed("nodes", {"id": name, "workflow_id": "wf-1", "name": name, "node_type": kind, "config": {}})
    return steps


async def test_a_writer_brings_the_files_of_the_last_step_that_worked(start, writer, outside):
    writer.makes_first = early
    await start("slack")
    assert told(outside) == [(writer.sums_up,), RESULT[1]]


async def test_a_writer_brings_what_it_names_too(start, writer, outside):
    writer.makes_first, writer.sums_up = early, "See A.docx"
    await start("slack")
    assert told(outside) == [("See A.docx",), ("a.docx", BYTES), RESULT[1]]


async def test_of_files_from_earlier_steps_only_the_sender_hears_without_their_names(start, writer, outside):
    writer.makes_first = early
    await start("slack", makes=lambda thread_id: [])
    assert told(outside) == [(f"{writer.sums_up}\n\n{answer_files.EARLIER_NOTE}",)]


async def test_no_such_line_when_one_of_them_is_named_and_sent(start, writer, outside):
    writer.makes_first, writer.sums_up = early, "Everything is in A.docx"
    await start("slack", makes=lambda thread_id: [])
    assert told(outside) == [("Everything is in A.docx",), ("a.docx", BYTES)]


async def test_no_such_line_when_no_step_made_a_file(start, writer, outside):
    await start("slack", makes=lambda thread_id: [])
    assert told(outside) == [(writer.sums_up,)]


async def test_after_a_rejection_a_writer_brings_nothing_and_says_why(start, writer, outside, answer):  # noqa: F811
    writer.makes_first = early
    await start("slack", REVIEWER)
    await answer("rejected")
    assert told(outside)[-1] == (f"{writer.sums_up}\n\n{REJECTED_NOTE}",)
    assert all(len(said) == 1 for said in told(outside))


async def test_no_such_line_after_a_step_that_the_guard_has_blocked(start, writer, outside):
    writer.makes_first, writer.ends = early, ["write:failure:PIIDetectedError"]
    await start("slack")
    assert told(outside) == [(writer.sums_up,)]


async def test_texts_that_were_only_joined_are_the_answer_of_no_step(start, writer, outside):
    """What the final response node does when its model fails."""
    writer.makes_first, writer.sums_up = early, "Draft ready\n\n---\n\nMemo ready"
    await start("slack")
    assert told(outside) == [(writer.sums_up,), RESULT[1]]


# -- what is held back ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("form", [*FORMS, *CHANGED])
@pytest.mark.parametrize("why", ["rejected", "blocked"])
async def test_no_form_of_a_link_to_a_file_that_is_held_back_goes_out(start, steps, outside, answer, why, form):  # noqa: F811
    def salaries(thread_id: str) -> list:
        file = made(thread_id, "salaries.xlsx", 2)
        steps.reply = "Not mailed: " + written(form, file["file_url"])
        return [file]

    if why == "blocked":
        steps.ends = ["write:failure:PIIDetectedError"]
        await start("slack", makes=salaries)
    else:
        steps.makes_first = salaries
        await start("slack", REVIEWER)
        await answer("rejected")
    assert told(outside)[-1][0].startswith("Not mailed:")
    assert "alaries" not in str(told(outside)) and "token" not in str(told(outside))


def test_an_entity_with_more_digits_than_python_reads_hides_no_link():
    file = made("t", "salaries.xlsx", 2)
    text = f"&#{'9' * 5000};{file['file_url']}"
    assert [found["storage_path"] for found in answer_sender.linked_files(text, "t")] == [file["storage_path"]]
    assert "token" not in answer_sender._without_links(text, {}, answer_sender.marks_of(file["storage_path"]))


def test_a_long_text_does_not_hold_up_the_rewriting():
    began = time.monotonic()
    for part in ("[", "[a]", "[a", "- ", " ", "](https://a.b ", "\n", " \n", "%25", "&amp;", "\\", "\u200b", "0", "agent-outputs/", "agent-outputs/t/a "):
        text = (part * 100_000)[:100_000]
        assert answer_sender.linked_files(text, "t") == []
        assert answer_sender._without_links(text, {}, {"k"}) == text
    assert time.monotonic() - began < 10


async def test_after_a_rejection_no_file_is_sent_or_linked(start, steps, outside, answer, fake_redis):  # noqa: F811
    def salaries(thread_id: str) -> list:
        file = made(thread_id, "salaries.xlsx", 2)
        steps.reply = f"Not mailed: [salaries]({file['file_url']})"
        return [file]

    steps.makes_first = salaries
    await start("slack", REVIEWER)
    await answer("rejected")
    await try_again(fake_redis)
    assert told(outside) == [("Your request was not approved.",), (f"Not mailed: salaries\n\n{REJECTED_NOTE}",)]


@pytest.mark.parametrize("then", [REVIEWER, ASKER])
async def test_a_later_step_that_goes_on_brings_none_either(start, steps, outside, answer, then):  # noqa: F811
    await start("slack", REVIEWER, then)
    await answer("rejected")
    if then == REVIEWER:
        await answer()
    else:
        await routing_agent.route_incoming_message("chan-sl-1", "slack", "blue", {}, PAYLOAD)
    assert told(outside)[-1] == (f"Memo ready\n\n{REJECTED_NOTE}",)
    assert all(len(said) == 1 for said in told(outside))


async def test_when_nobody_can_tell_whether_a_step_was_rejected_no_file_is_sent(start, steps, outside, monkeypatch):  # noqa: F811
    def linked(thread_id: str) -> list:
        file = made(thread_id)
        steps.reply = f"Get [it]({file['file_url']})"
        return [file]

    monkeypatch.setattr(answer_files.approval_dal, "list_on_thread", down)
    await start("telegram", makes=linked)
    assert told(outside) == [(f"Get it\n\n{answer_files.NOT_CHECKED_NOTE}",)]


async def down(*_):
    raise RuntimeError("secret detail")


async def test_the_sender_hears_so_too_when_the_answer_has_no_link(start, outside, monkeypatch):
    monkeypatch.setattr(answer_files.approval_dal, "list_on_thread", down)
    await start("telegram")
    assert told(outside) == [(f"Memo ready\n\n{answer_files.NOT_CHECKED_NOTE}",)]


async def test_when_nobody_knows_whether_files_were_made_nothing_is_said_of_them(start, outside, monkeypatch):
    monkeypatch.setattr(answer_files.pause_gate, "state_of", down)
    await start("telegram")
    assert told(outside) == RESULT[:1]


def guards(fake_db, **guard) -> None:
    fake_db.rows("workflows")[0]["pii_guard_config"] = {
        "enabled": True, "pii_types": ["email"], "apply_to_input": True, "apply_to_output": True, **guard,
    }


async def test_the_guard_of_the_workflow_reads_the_names_too(start, steps, outside, fake_db):  # noqa: F811
    guards(fake_db, strategy="redact")
    await start("slack", makes=lambda thread_id: [made(thread_id, "ann@example.com.xlsx")])
    [(text,), (name, data)] = told(outside)
    assert data == BYTES and "ann" not in name and name.endswith(".xlsx")


async def test_a_link_never_says_what_the_guard_has_taken_out_of_the_name(start, outside, fake_db):
    guards(fake_db, strategy="redact")
    outside.refuses["files.getUploadURLExternal"] = REFUSALS["no scope"][2]
    await start("slack", makes=lambda thread_id: [made(thread_id, "ann@example.com.xlsx")])
    assert len(told(outside)) == 2 and "ann" not in str(told(outside)) and "https://" not in str(told(outside))


async def test_a_file_whose_name_the_guard_blocks_is_neither_sent_nor_linked(start, steps, outside, fake_db):  # noqa: F811
    guards(fake_db, strategy="block")

    def blocked(thread_id: str) -> list:
        old, new = made(thread_id, "ann@example.com.xlsx"), made(thread_id, "ann@example.com.xlsx", 2)
        steps.reply = f"[It]({old['file_url']}) is ready"
        return [old, new]

    await start("slack", makes=blocked)
    assert told(outside) == [("It is ready",)]


async def test_the_files_of_a_step_that_the_guard_has_blocked_are_neither_sent_nor_linked(start, steps, outside):  # noqa: F811
    def blocked(thread_id: str) -> list:
        file = made(thread_id)
        steps.reply = f"Blocked. {file['file_url']}"
        return [file]

    steps.ends = ["write:failure:PIIDetectedError"]
    await start("slack", makes=blocked)
    assert told(outside) == [("Blocked. (not sent)",)]


async def test_a_result_with_nothing_to_send_and_no_text_says_so(start, steps, outside):  # noqa: F811
    steps.reply = ""
    await start("telegram", makes=lambda thread_id: [made("trigger_other")])
    assert told(outside) == [(NOTHING_TO_SHOW,)]


async def test_after_an_answer_of_the_sender_they_come_too(start, steps, outside):  # noqa: F811
    steps.makes_first = lambda thread_id: [made(thread_id, "draft.docx", 2)]
    await start("slack", ASKER)
    await routing_agent.route_incoming_message("chan-sl-1", "slack", "blue", {}, PAYLOAD)
    assert told(outside) == [("Question 0?",), *RESULT]


async def test_a_workflow_that_ends_at_its_limit_brings_what_it_made(start, steps, outside, limited):  # noqa: F811
    steps.makes_first = lambda thread_id: [made(thread_id)]
    limited(2)
    await start("telegram")
    assert told(outside) == [(AT_LIMIT,), RESULT[1]]


async def test_of_a_file_with_the_same_name_only_the_last_is_sent(start, steps, outside, answer):  # noqa: F811
    steps.makes_first = lambda thread_id: [made(thread_id, number=2)]
    await start("telegram", REVIEWER)
    await answer()
    assert told(outside) == RESULT


async def test_a_result_without_text_does_not_say_so_beside_a_file(start, steps, outside):  # noqa: F811
    steps.reply = ""
    await start("telegram")
    assert told(outside) == RESULT[1:]


async def test_a_workflow_sends_no_file_of_another_run(start, outside):
    await start("telegram", makes=lambda thread_id: [made("trigger_other")])
    assert told(outside) == RESULT[:1]


async def test_an_approved_step_that_only_makes_a_file_brings_it(start, steps, outside, answer):  # noqa: F811
    steps.reply = ""
    await start("slack", REVIEWER)
    await answer()
    assert told(outside) == [(run_origin.DONE_MESSAGE,), RESULT[1]]


# -- the size ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("here", [True, False], ids=["kept here", "in Supabase"])
async def test_the_storage_tells_the_size_of_a_file(monkeypatch, tmp_path, here):
    path = "agent-outputs/t/document/a.docx"
    monkeypatch.setenv("FILE_STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(storage_dal, "keeps_files_itself", lambda: here)
    bucket = SimpleNamespace(info=lambda asked: {"size": len(BYTES)} if asked == path else {})
    monkeypatch.setattr(storage_dal, "db_manager", SimpleNamespace(
        client=SimpleNamespace(storage=SimpleNamespace(from_=lambda name: bucket)),
    ))
    await local_files.write(path, BYTES)
    assert await storage_dal.size_of(path) == len(BYTES)
