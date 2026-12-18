"""The files of a message are read at the same time, four at most. What comes of it is the same as one after the other."""

import asyncio
import gc
import threading
from contextlib import aclosing
from contextvars import ContextVar
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from app.dal import storage_dal
from app.features.agents import plan_attachments
from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.channels import file_processor, ocr_extractor, office_text
from app.features.channels.long_documents import Room
from app.features.rag.document_processor import _extract_image_ocr
from app.features.workflow import agent_tester, pdf_policy, stop, workflow_executor
from app.utils import short_process
from tests.features.agents.test_the_chat_hears_of_the_reading import ME, attached
from tests.features.agents.test_what_an_agent_says import chat  # noqa: F401
from tests.features.documents.test_long_documents import WORD, files, pdf, word  # noqa: F401

NAMES = [f"{letter}.pdf" for letter in "abcdef"]
told: ContextVar[str] = ContextVar("told", default="")


@pytest.fixture(autouse=True)
async def nothing_is_left():
    """No test may leave a task behind, or an exception that nobody looked at."""
    lost = []
    asyncio.get_running_loop().set_exception_handler(lambda loop, context: lost.append(context["message"]))
    before = asyncio.all_tasks()
    yield
    assert asyncio.all_tasks() - before <= {asyncio.current_task()}
    gc.collect()
    await asyncio.sleep(0)
    assert lost == []


@pytest.fixture
def reading(monkeypatch):
    """Each file is read until its name is in ``opened``. One of ``broken`` fails then."""
    class Reading:
        def __init__(self):
            self.began, self.ended, self.cancelled, self.broken, self.told = [], [], [], set(), []
            self.opened = {name: asyncio.Event() for name in NAMES}

        def open(self, *names):
            for name in names:
                self.opened[name].set()

        async def until_begun(self, count):
            async with asyncio.timeout(5):
                while len(self.began) < count:
                    await asyncio.sleep(0)
            for _ in range(50):  # one more would begin now
                await asyncio.sleep(0)
            assert len(self.began) == count

        async def read(self, attachment, **options):
            name = attachment["original_name"]
            self.began.append(name)
            self.told.append(told.get())
            try:
                await self.opened[name].wait()
            except asyncio.CancelledError:
                await asyncio.sleep(0)  # it has something to close
                self.cancelled.append(name)
                raise
            self.ended.append(name)
            if name in self.broken:
                raise RuntimeError("broken")
            return {**attachment, "extracted_text": f"text of {name}"}

    reading = Reading()
    monkeypatch.setattr(file_processor, "process_raw_attachment", reading.read)
    return reading


@pytest.fixture(params=["chat", "read_new_files"])
def events(request, chat, reading):  # noqa: F811
    """The events of both ways to read the files of a message."""
    chat.model.script[:] = ["Done."]

    def events(*names):
        sent = [attached(name) for name in names]
        if request.param == "read_new_files":
            return file_processor.read_new_files(sent, ME, None, None, keep_unreadable=False)
        return agent_tester.agent_events(
            agent_tester.run_standalone_agent_stream(GENERAL_AGENT_ID, "Go", attachments=sent, requester_user_id=ME),
        )

    return events


def follow(stream) -> tuple[list[dict], asyncio.Task]:
    seen: list[dict] = []

    async def run():
        async with asyncio.timeout(10), aclosing(stream):
            async for event in stream:
                seen.append(event)

    return seen, asyncio.create_task(run())


def names_of(seen: list[dict], kind: str) -> list[str]:
    return [event["filename"] for event in seen if event["type"] == kind]


# -- at the same time -------------------------------------------------------------------------------------------------


async def test_four_are_read_at_once_and_the_next_when_one_is_done(events, reading):
    seen, task = follow(events(*NAMES))
    await reading.until_begun(4)
    assert names_of(seen, "doc_progress") == NAMES[:4] and names_of(seen, "doc_done") == []
    reading.open("c.pdf")
    await reading.until_begun(5)
    assert names_of(seen, "doc_progress") == NAMES[:5] and names_of(seen, "doc_done") == ["c.pdf"]
    reading.open(*NAMES)
    await task
    assert sorted(names_of(seen, "doc_done")) == NAMES == names_of(seen, "doc_progress")


async def test_they_keep_their_order_whichever_is_done_first(reading):
    sent = [attached("a.pdf"), attached("b.pdf", extracted_text="read"), attached("c.pdf"), attached("d.pdf")]
    seen, task = follow(file_processor.read_new_files(sent, ME, None, None, keep_unreadable=True))
    await reading.until_begun(3)
    for count, name in enumerate(["d.pdf", "c.pdf", "a.pdf"], 1):
        reading.open(name)
        while len(names_of(seen, "doc_done")) < count:
            await asyncio.sleep(0)
    await task
    assert names_of(seen, "doc_done") == ["d.pdf", "c.pdf", "a.pdf"]
    assert [file["extracted_text"] for file in seen[-1]["attachments"]] == ["text of a.pdf", "read", "text of c.pdf", "text of d.pdf"]
    assert "extracted_text" not in sent[0]
    assert [(e["type"], e["index"]) for e in seen[:-1]] == [
        *(("doc_progress", index) for index in (0, 2, 3)), *(("doc_done", index) for index in (3, 2, 0)),
    ]


async def test_the_agent_gets_them_in_their_order(chat, reading):  # noqa: F811
    chat.model.script[:] = ["Done."]
    sent = [attached(name) for name in NAMES[:3]]
    _, task = follow(agent_tester.run_standalone_agent_stream(GENERAL_AGENT_ID, "Go", attachments=sent, requester_user_id=ME))
    await reading.until_begun(3)
    for count, name in enumerate(["c.pdf", "b.pdf", "a.pdf"], 1):
        reading.open(name)
        while len(reading.ended) < count:
            await asyncio.sleep(0)
    await task
    given = chat.given()
    assert given.index("text of a.pdf") < given.index("text of b.pdf") < given.index("text of c.pdf")


async def test_each_reading_knows_for_whom_it_works(events, reading):
    told.set("ann")
    reading.open(*NAMES)
    _, task = follow(events("a.pdf", "b.pdf"))
    await task
    assert reading.told == ["ann", "ann"]


async def test_the_images_of_a_bot_are_read_at_once_too(monkeypatch):
    together = asyncio.Barrier(3)

    async def download(path):
        return path.encode()

    async def sees(data, name):
        async with asyncio.timeout(5):
            await together.wait()
        return f"text of {data.decode()}"

    monkeypatch.setattr(storage_dal, "download_file", download)
    monkeypatch.setattr(ocr_extractor, "extract_text_with_fallback_model", sees)
    sent = [{"file_type": "image", "unread": True, "original_name": "a.png", "storage_path": path} for path in "abc"]
    sent.insert(1, {"file_type": "pdf", "extracted_text": "read"})
    read = await file_processor.read_images_left(sent, None)
    assert [file["extracted_text"] for file in read] == ["text of a", "read", "text of b", "text of c"]


async def test_the_documents_reader_gets_one_at_a_time(monkeypatch):
    """It reads one after the other. Those that wait there would use up the time that a request may take."""
    at_work, most, asked = 0, 0, []
    real = httpx.AsyncClient

    async def answer(request):
        nonlocal at_work, most
        at_work += 1
        most = max(most, at_work)
        for _ in range(20):
            await asyncio.sleep(0)
        at_work -= 1
        asked.append(request.url.path)
        return httpx.Response(200, json={"extracted_text": "seen", "document_id": "d", "total_pages": 1})

    async def download(path):
        return b"x"

    monkeypatch.setenv("DOCUMENTS_READER_URL", "http://reader")
    monkeypatch.setattr(storage_dal, "download_file", download)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer)))
    sent = [attached(f"{n}", file_type=kind) for n, kind in enumerate(["image", "pdf", "document", "image"])]
    _, task = follow(file_processor.read_new_files(sent, ME, "paddleocr", None, keep_unreadable=True))
    await task
    assert most == 1 and sorted(asked) == ["/ocr/image"] * 2 + ["/pdf/upload"] * 2


@pytest.mark.parametrize("photos", [1, 2])
def test_an_image_of_a_knowledge_base_does_not_wait_for_a_photo_of_the_chat(monkeypatch, photos):
    """It is read in an event loop of its own, while that of the chat stands still and can give nothing back.

    With two photos, one of them waits for its turn. The reader answers one request after the other.
    """
    arrived, stands_still, read = threading.Event(), threading.Event(), []

    class Reader(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            arrived.set()
            stands_still.wait(10)
            answer = b'{"extracted_text": "seen"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args):
            pass

    async def chat_and_knowledge_base():
        chat = [asyncio.create_task(ocr_extractor.extract_text_from_image(b"x", "a.png")) for _ in range(photos)]
        await asyncio.to_thread(arrived.wait, 10)
        stands_still.set()
        read.append(_extract_image_ocr(b"x", "b.png", None))
        read.extend(await asyncio.gather(*chat))

    with HTTPServer(("127.0.0.1", 0), Reader) as reader:
        threading.Thread(target=reader.serve_forever, daemon=True).start()
        monkeypatch.setenv("DOCUMENTS_READER_URL", f"http://127.0.0.1:{reader.server_port}")
        worker = threading.Thread(target=lambda: asyncio.run(chat_and_knowledge_base()), daemon=True)
        worker.start()
        worker.join(10)
        reader.shutdown()
    assert read == ["seen"] * (photos + 1)


@pytest.fixture
def reader_is_busy(monkeypatch):
    """The documents-reader works for somebody else. ``asked`` are the images that the fallback model got."""
    async def download(path):
        return b"x"

    async def fallback(data, name):
        asked.append(name)
        return "seen by the model"

    def never(**kwargs):
        raise AssertionError("the reader was asked")

    asked: list[str] = []
    monkeypatch.setenv("DOCUMENTS_READER_URL", "http://reader")
    monkeypatch.setattr(storage_dal, "download_file", download)
    monkeypatch.setattr(ocr_extractor, "extract_text_with_fallback_model", fallback)
    monkeypatch.setattr(httpx, "AsyncClient", never)
    return asked


async def test_nobody_waits_for_the_documents_reader_without_end(reader_is_busy, monkeypatch):
    """After the time that a request may take it counts as one that does not answer."""
    monkeypatch.setattr(ocr_extractor, "READER_SECONDS", 0.05, raising=False)
    sent = [attached(kind, file_type=kind) for kind in ("image", "pdf", "document")]
    async with ocr_extractor.reader_turn:
        seen, task = follow(file_processor.read_new_files(sent, ME, "paddleocr", None, keep_unreadable=True))
        await task
    image, *documents = seen[-1]["attachments"]
    assert image["extracted_text"] == "seen by the model" and reader_is_busy == ["image"]
    assert [file["document_id"] for file in documents] == [None, None]


async def test_who_leaves_while_a_file_waits_for_the_documents_reader_ends_it(reader_is_busy):
    async with ocr_extractor.reader_turn:
        seen, task = follow(file_processor.read_new_files([attached("a", file_type="image")], ME, "paddleocr", None, keep_unreadable=True))
        while not seen:
            await asyncio.sleep(0)
        for _ in range(50):
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert reader_is_busy == [] and names_of(seen, "doc_done") == []
    async with asyncio.timeout(1), ocr_extractor.reader_turn:
        pass


# -- what is parsed in a process of this server -------------------------------------------------------------------------


@pytest.fixture
def parsing(monkeypatch):
    """How many processes were at work at once, at ``most``. With ``meet`` each waits for the others."""
    class Parsing:
        now, most, meet = 0, 0, None

    parsing, lock, real = Parsing(), threading.Lock(), short_process._talk

    def talk(*args):
        with lock:
            parsing.now += 1
            parsing.most = max(parsing.most, parsing.now)
        try:
            if parsing.meet:
                parsing.meet.wait(10)
            return real(*args)
        finally:
            with lock:
                parsing.now -= 1

    monkeypatch.setattr(short_process, "_talk", talk)
    monkeypatch.setattr(short_process, "_turns", None)
    return parsing


async def test_one_message_has_one_process_that_parses(files, parsing):  # noqa: F811
    """Each may take hundreds of megabytes."""
    sent = [await files(word(f"file {n}"), f"{n}.docx", WORD) for n in range(2)]
    sent += [await files(pdf(2, 2), f"{n}.pdf", "application/pdf") for n in range(2)]
    seen, task = follow(file_processor.read_new_files(sent, ME, "auto", None, keep_unreadable=False))
    await task
    assert parsing.most == 1 and all(file["extracted_text"] for file in seen[-1]["attachments"])


async def test_the_files_of_one_person_do_not_delay_those_of_another(files, parsing):  # noqa: F811
    parsing.meet = threading.Barrier(2)
    sent = [await files(word(f"file {n}"), f"{n}.docx", WORD) for n in range(2)]
    both = [follow(file_processor.read_new_files([file], ME, "auto", None, keep_unreadable=False)) for file in sent]
    for seen, task in both:
        await task
        assert seen[-1]["attachments"][0]["extracted_text"].startswith("file")


async def test_a_file_that_waits_for_its_room_lets_an_earlier_one_parse(files, parsing, monkeypatch):  # noqa: F811
    """Photos and Word files, of which the first comes after the others are parsed."""
    names = ["0.docx", "a.png", "1.docx", "2.docx", "b.png", "3.docx"]
    sizes = {"0": 15_000, "1": 15_000, "2": 15_000, "3": 9_000}
    sent = [await files(*((b"x", name, "image/png") if "png" in name else (word(name[0] * sizes[name[0]]), name, WORD))) for name in names]
    others_parsed = asyncio.Event()
    others_parsed.set()
    parsed, download, read_office = [], storage_dal.download_file, office_text.read_office

    async def sees(data, name, guard):
        await others_parsed.wait()
        return f"text of {name}"

    async def no_model():
        return None

    async def late(path):
        if path == sent[0]["storage_path"]:
            await others_parsed.wait()
        return await download(path)

    async def parse(kind, data):
        result = await read_office(kind, data)
        parsed.append(result[0][0][0])
        if set(parsed) >= {"1", "2"}:
            others_parsed.set()
        return result

    monkeypatch.setattr(pdf_policy, "resolve_llm_for_ocr", no_model)
    monkeypatch.setattr(file_processor, "_process_image_ocr", sees)
    monkeypatch.setattr(storage_dal, "download_file", late)
    room = Room()
    one_by_one = [await file_processor.process_raw_attachment(file, pdf_ocr_mode="auto", room=room) for file in sent]
    assert [bool(file.get("long_document")) for file in one_by_one] == [False, False, False, True, False, True]

    others_parsed.clear()
    monkeypatch.setattr(office_text, "read_office", parse)
    seen, task = follow(file_processor.read_new_files(sent, ME, "auto", None, keep_unreadable=False))
    await task
    assert parsed.index("0") >= 2 and parsing.most == 1
    assert seen[-1]["attachments"] == one_by_one


# -- the room of a message --------------------------------------------------------------------------------------------


async def test_long_documents_get_their_room_in_the_order_of_the_message(files, monkeypatch):  # noqa: F811
    sizes = [15_000, 15_000, 15_000, 9_000]
    sent = [await files(f"{n}".encode() * size, f"{n}.txt", "text/plain") for n, size in enumerate(sizes)]
    room = Room()
    one_by_one = [await file_processor.process_raw_attachment(file, pdf_ocr_mode="auto", room=room) for file in sent]
    assert [bool(file.get("long_document")) for file in one_by_one] == [False, False, True, True]

    read = [asyncio.Event() for _ in sent]
    real = office_text.read_text_file

    async def last_first(data, mime):
        text = await real(data, mime)
        number = int(text[0][0])
        if number + 1 < len(read):
            await read[number + 1].wait()
        read[number].set()
        return text

    monkeypatch.setattr(office_text, "read_text_file", last_first)
    seen, task = follow(file_processor.read_new_files(sent, ME, "auto", None, keep_unreadable=False))
    await task
    assert seen[-1]["attachments"] == one_by_one


async def test_a_file_that_takes_no_room_keeps_nobody_waiting_for_good(files, monkeypatch):  # noqa: F811
    """One that breaks, and an image, before a document."""
    sent = [await files(b"x", "a.docx", file_processor.TEXT_TYPES[".txt"]), await files(b"x", "b.png", "image/png"),
            await files(b"The text", "c.txt", "text/plain")]
    sent[0]["file_type"] = "document"
    seen, task = follow(file_processor.read_new_files(sent, ME, "auto", None, keep_unreadable=True))
    await task
    assert seen[-1]["attachments"][0]["unread"] and seen[-1]["attachments"][2]["extracted_text"] == "The text"


# -- what goes wrong --------------------------------------------------------------------------------------------------


async def test_one_that_cannot_be_read_leaves_the_others(reading):
    reading.broken = {"b.pdf"}
    reading.open(*NAMES)
    sent = [attached(name) for name in NAMES]
    seen, task = follow(file_processor.read_new_files(sent, ME, None, None, keep_unreadable=True))
    await task
    read = seen[-1]["attachments"]
    assert read[1] == sent[1] and all(file["extracted_text"] for file in read[:1] + read[2:])
    assert sorted(names_of(seen, "doc_done")) == NAMES


async def test_the_first_that_fails_is_named_and_the_rest_is_ended(reading):
    reading.broken = {"b.pdf", "c.pdf"}
    _, task = follow(file_processor.read_new_files([attached(name) for name in NAMES], ME, None, None, keep_unreadable=False))
    await reading.until_begun(4)
    reading.open("c.pdf", "b.pdf")
    with pytest.raises(file_processor.FileNotReadError, match="'b.pdf'"):
        await task
    assert sorted(reading.cancelled) == ["a.pdf", "d.pdf"] and len(reading.began) == 4


async def test_in_the_chat_of_an_agent_an_error_ends_the_rest_too(chat, reading):  # noqa: F811
    reading.broken = {"b.pdf"}
    sent = [attached(name) for name in NAMES[:3]]
    _, task = follow(agent_tester.run_standalone_agent_stream(GENERAL_AGENT_ID, "Go", attachments=sent, requester_user_id=ME))
    await reading.until_begun(3)
    reading.open("b.pdf")
    with pytest.raises(RuntimeError, match="broken"):
        await task
    assert sorted(reading.cancelled) == ["a.pdf", "c.pdf"] and chat.model.calls == []


# -- the person leaves or stops ---------------------------------------------------------------------------------------


async def test_who_leaves_ends_every_reading(events, reading):
    _, task = follow(events(*NAMES))
    await reading.until_begun(4)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert sorted(reading.cancelled) == NAMES[:4] and len(reading.began) == 4


async def test_a_stream_that_is_closed_between_two_events_ends_every_reading(events, reading):
    reading.open("a.pdf")
    async with aclosing(events(*NAMES)) as stream:
        async for event in stream:
            if event["type"] == "doc_done":
                break
    assert sorted(reading.cancelled) == NAMES[1:4]


async def test_stop_ends_every_reading(chat, reading):  # noqa: F811
    sent = [attached(name) for name in NAMES]
    stream = agent_tester.run_standalone_agent_stream(GENERAL_AGENT_ID, "Go", attachments=sent, requester_user_id=ME)
    seen, task = follow(agent_tester.agent_events(stream))
    await reading.until_begun(4)
    reading.open("b.pdf")
    await reading.until_begun(5)
    assert (await stop.stop_thread(seen[0]["thread_id"])).stopped
    await task
    assert seen[-1]["type"] == "terminated" and sorted(reading.cancelled) == ["a.pdf", "c.pdf", "d.pdf", "e.pdf"]
    [row] = chat.db.rows("agent_chat_history")
    assert [file.get("extracted_text") for file in row["attachments"]] == [None, "text of b.pdf", None, None, None, None]
    assert chat.model.calls == []


async def test_a_plan_that_is_closed_ends_every_reading(reading, fake_db):
    reading.open("a.pdf")
    async with aclosing(plan_attachments.add_attachments("c-1", ME, [], [attached(name) for name in NAMES[:3]])) as stream:
        async for event in stream:
            if event["type"] == "doc_done":
                break
    assert sorted(reading.cancelled) == ["b.pdf", "c.pdf"]


async def test_a_workflow_that_cannot_tell_of_the_reading_ends_it(reading):
    async def publish(run_id, event):
        if event["type"] == "doc_done":
            raise ConnectionError

    reading.open("a.pdf")
    with pytest.raises(ConnectionError):
        await workflow_executor._ensure_attachments_processed(
            [attached(name) for name in NAMES[:3]], "wf-1", ME, publish_fn=publish, run_id="r-1",
        )
    assert sorted(reading.cancelled) == ["b.pdf", "c.pdf"]
