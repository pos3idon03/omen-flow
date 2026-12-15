"""The mode ``auto`` reads files without another service. A model is paid only for pages that are scanned, and what was not read is told."""

import asyncio
import io
import json
import multiprocessing
import os
import time
import tracemalloc
import unicodedata
import zipfile

import docx
import fitz
import openpyxl
import pptx
import pytest

from app.dal import storage_dal
from app.features.channels import document_extractor, file_processor, office_text, pdf_pages
from app.features.channels.file_processor import type_of, validate_file
from app.features.channels.long_documents import Room
from app.features.workflow import pdf_policy
from app.features.workflow.human_message import build_human_message
from app.utils import short_process

PATH = f"people/ann/x/{'a' * 32}_a"
WORDS = "The quick brown fox jumps over the lazy dog, and the report says why it did so at length."
GREEK = "Η Αθήνα είναι η πρωτεύουσα της Ελλάδας."
TYPES = {
    "pdf": "application/pdf", "document": "application/msword", "excel": "application/vnd.ms-excel",
    "powerpoint": "application/vnd.ms-powerpoint",
}


def picture(size: int = 50) -> bytes:
    image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, size, size))
    image.clear_with(180)
    return image.tobytes("png")


def pdf(*pages: str, rotation: int = 0) -> bytes:
    """One page for each word: ``text``, ``scan``, ``stamped`` (a scan with a few words on it), ``logo``, ``blank`` or ``table``."""
    document = fitz.open()
    for number, kind in enumerate(pages, 1):
        page = document.new_page()
        if kind in ("text", "logo", "table"):
            page.insert_text((50, 100), f"This is page {number}.\n{WORDS}\n{WORDS}")
        if kind in ("scan", "stamped"):
            page.insert_image(page.rect, stream=picture(), keep_proportion=False)
        if kind == "stamped":
            page.insert_text((50, 50), f"Signed, page {number}")
        if kind == "logo":
            page.insert_image(fitz.Rect(450, 20, 550, 80), stream=picture())
        if kind == "letters":
            for shape in range(300):
                page.draw_circle((50 + shape, 100), 2, fill=(0, 0, 0))
        if kind == "table":
            for row in range(4):
                page.draw_line((50, 300 + row * 20), (350, 300 + row * 20))
            for column in range(3):
                page.draw_line((50 + column * 150, 300), (50 + column * 150, 360))
            for row in range(3):
                for column in range(2):
                    page.insert_text((55 + column * 150, 314 + row * 20), f"cell {row}{column}")
            page.insert_text((50, 500), "After the table.")
        page.set_rotation(rotation)
    return document.tobytes()


class Reader:
    """Reads a file as a run does. ``asked`` has the pages that the model was asked about."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.says = lambda name: f"seen on {name}"
        self.content: bytes | None = b""
        self.patch: pytest.MonkeyPatch

    async def model(self, image: bytes, name: str, *args, **kwargs):
        self.asked.append(name.removeprefix("a.pdf_").removesuffix(".png"))
        return self.says(name)

    async def __call__(self, kind: str, content: bytes | None, mode: str = "auto", model: str | None = "m", mime: str = "") -> str:
        """What the agent is told."""
        self.content = content
        sent = {"file_type": kind, "mime_type": mime or TYPES.get(kind, ""), "original_name": f"a.{kind}", "storage_path": PATH}
        read = await file_processor.process_raw_attachment(sent, pdf_ocr_mode=mode, llm_model=model)
        return build_human_message("Go", [read]).content


@pytest.fixture
def read(monkeypatch):
    reader = Reader()
    reader.patch = monkeypatch

    async def stored(path):
        return reader.content

    async def not_shared(*args):
        return None

    monkeypatch.setattr(short_process, "_turns", None)
    monkeypatch.setattr(file_processor, "_batches", asyncio.Semaphore(2))
    monkeypatch.setattr(file_processor, "_get_file_bytes", stored)
    monkeypatch.setattr(file_processor, "_share", not_shared)
    monkeypatch.setattr(file_processor, "_extract_single_image", reader.model)
    monkeypatch.delenv("DOCUMENTS_READER_URL", raising=False)
    monkeypatch.delenv("PDF_OCR_MAX_PAGES", raising=False)
    return reader


# -- PDF ------------------------------------------------------------------------------------------------------------

async def test_pages_with_text_cost_nothing(read, monkeypatch):
    monkeypatch.setenv("PDF_OCR_MAX_PAGES", "2")
    told = await read("pdf", pdf(*["text"] * 60))
    assert read.asked == [] and "not read" not in told
    assert told.index("--- Page 1 ---\nThis is page 1.") < told.index("--- Page 60 ---\nThis is page 60.")


@pytest.mark.parametrize("rotation", [0, 90])
async def test_only_scanned_pages_go_to_the_model(read, rotation):
    told = await read("pdf", pdf("text", "scan", "blank", "stamped", "logo", "letters", rotation=rotation))
    assert read.asked == ["page2", "page4", "page6"] and "not read" not in told
    for number, text in ((1, "This is page 1."), (2, "seen on a.pdf_page2"), (3, "(no text)"), (4, "seen on a.pdf_page4"),
                         (5, "This is page 5."), (6, "seen on")):
        assert f"--- Page {number} ---\n{text}" in told


async def test_a_logo_on_each_page_is_no_scan(read):
    await read("pdf", pdf(*["logo"] * 10))
    assert read.asked == []


async def test_a_table_becomes_markdown_where_it_stands(read):
    told = await read("pdf", pdf("table"))
    assert "| cell 00 | cell 01 |\n| --- | --- |\n| cell 10 | cell 11 |" in told
    assert told.index("This is page 1.") < told.index("cell 00") < told.index("After the table.")
    assert told.count("cell 10") == 1


async def test_the_limit_is_for_scanned_pages_and_the_others_are_named(read, monkeypatch):
    monkeypatch.setenv("PDF_OCR_MAX_PAGES", "2")
    told = await read("pdf", pdf("scan", "text", "scan", "scan", "text", "scan", "scan"))
    assert read.asked == ["page1", "page3"] and "This is page 5." in told
    assert "Of the 7 pages of this PDF, these were not read: 4, 6-7. Tell the user" in told
    assert "--- Page 6 ---\n(this page was not read)" in told.replace("\n\n(", "\n(")


async def test_without_a_model_the_text_is_read_and_the_rest_is_named(read):
    told = await read("pdf", pdf("text", "stamped"), model=None)
    assert read.asked == [] and "This is page 1." in told and "not their pictures: 2." in told
    assert "Signed, page 2\n(only the text of this page" in told and "these were not read" not in told


async def test_a_model_that_sees_nothing_is_not_asked_on_and_on(read):
    read.says = lambda name: None
    told = await read("pdf", pdf(*["scan"] * 20, "text"))
    assert len(read.asked) <= 4 and "these were not read: 1-20." in told and "This is page 21." in told


async def test_a_page_that_fails_is_told_apart_from_an_empty_one(read):
    read.says = lambda name: {"a.pdf_page1.png": "", "a.pdf_page2.png": None}.get(name, "words")
    told = await read("pdf", pdf("scan", "scan", "scan"))
    assert "these were not read: 2." in told and "--- Page 1 ---\n(no text)" in told and "--- Page 3 ---\nwords" in told


async def test_only_failures_in_a_row_end_the_asking(read):
    """Two fail, one is read, and two fail again."""
    bad = {f"a.pdf_page{number}.png" for number in (3, 4, 6, 7)}
    read.says = lambda name: None if name in bad else "words"
    told = await read("pdf", pdf(*["scan"] * 12))
    assert len(read.asked) == 12 and "these were not read: 3-4, 6-7." in told


@pytest.mark.parametrize("answer,expected", [
    ({"pages": [{"markdown": "words"}]}, "words"), ({"pages": [{"markdown": ""}]}, ""), ({"pages": []}, ""), (500, None),
])
async def test_the_ocr_service_says_whether_it_failed(monkeypatch, answer, expected):
    import httpx

    from app.features.channels.ocr_extractor import extract_text_with_ocr_api

    def service(request):
        return httpx.Response(answer) if isinstance(answer, int) else httpx.Response(200, json=answer)

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(service)))
    assert await extract_text_with_ocr_api(b"x", "a.png", "mistral/ocr", "k") == expected


@pytest.mark.parametrize("says,expected", [("", ""), ("words", "words"), (RuntimeError("no images"), None)])
async def test_the_readers_say_whether_a_model_failed(monkeypatch, says, expected):
    import litellm

    from app.features.channels.ocr_extractor import extract_text_with_llm_vision

    async def answer(**kwargs):
        if isinstance(says, Exception):
            raise says
        return litellm.ModelResponse(choices=[{"message": {"role": "assistant", "content": says}}])

    monkeypatch.setattr(litellm, "acompletion", answer)
    assert await extract_text_with_llm_vision(b"x", "a.png", "openai/gpt-4o", "k") == expected


def one_page(letters: int, picture_share: float = 0, rotation: int = 0) -> bytes:
    """A page with so many letters, in lines of ten, and a picture on this share of it."""
    document = fitz.open()
    page = document.new_page()
    if picture_share:
        page.insert_image(fitz.Rect(0, 0, page.rect.width, page.rect.height * picture_share), stream=picture(), keep_proportion=False)
    page.insert_text((20, 20), "\n".join("abcdefghij"[:letters - start] for start in range(0, letters, 10)), fontsize=5)
    page.set_rotation(rotation)
    return document.tobytes()


@pytest.mark.parametrize("letters,picture_share,calls", [
    (0, 1, 1), (147, 1, 1), (450, 1, 1), (600, 1, 0), (1000, 1, 0),  # a stamp and a header, or a background behind a text
    (147, 0.4, 0), (10, 0.06, 1), (0, 0.2, 1), (10, 0.03, 0), (0, 0.03, 0), (30, 0.06, 0),  # a receipt, or a logo
])
async def test_which_pages_with_a_picture_go_to_the_model(read, letters, picture_share, calls):
    await read("pdf", one_page(letters, picture_share))
    assert len(read.asked) == calls


async def test_the_text_of_a_scanned_page_is_not_lost_and_not_doubled(read):
    document = fitz.open(stream=pdf("scan"), filetype="pdf")
    document[0].insert_text((50, 50), "Received on 2026-03-12\nProtocol Number: 114523")
    read.says = lambda name: "The scan. RECEIVED  on 2026 03-12 by us."
    told = await read("pdf", document.tobytes())
    assert "by us.\nProtocol Number: 114523" in told and told.count("eceived on") == 0


@pytest.mark.parametrize("size,calls", [(8, 1), (1, 0)])
async def test_letters_drawn_as_one_shape(read, size, calls):
    """The small one is a logo."""
    document = fitz.open()
    shape = document.new_page().new_shape()
    for number in range(300):
        left, top = 50 + number % 30 * 2 * size, 100 + number // 30 * 3 * size
        shape.draw_rect(fitz.Rect(left, top, left + size, top + 1.2 * size))
    shape.finish(fill=(0, 0, 0), color=None)
    shape.commit()
    await read("pdf", document.tobytes())
    assert len(read.asked) == calls


@pytest.mark.parametrize("unknown", ["\ue012", "\ufffd", "\x03", "\u0301"])
def test_a_page_whose_font_does_not_say_its_letters_is_for_the_model(unknown):
    page = fitz.open().new_page()
    header = "The header of this page is in a good font. " * 5
    assert pdf_pages._is_scanned(page, f"{header}\n{f' {unknown}' * 300}", [])
    assert not pdf_pages._is_scanned(page, f"{header}\n{f' {unknown}' * 5}", [])
    for good in (unicodedata.normalize("NFD", GREEK * 10), "كِتَابٌ مُحَمَّدٌ " * 20):  # accents, and the vowels of Arabic, also two on a letter
        assert not pdf_pages._is_scanned(page, good, [])


@pytest.mark.parametrize("header", ["", "Invoice header in a good font. Company Ltd, Athens 2026."])
async def test_no_letters_are_invented_for_a_font_that_does_not_say_them(read, header):
    document = fitz.open()
    page = document.new_page()
    page.insert_font(fontname="F0", fontbuffer=fitz.Font("cjk").buffer)
    page.insert_text((40, 60), header)
    page.insert_text((40, 100), "\n".join([GREEK] * 20), fontname="F0", fontsize=10)
    for xref in range(1, document.xref_length()):
        if document.xref_get_key(xref, "ToUnicode")[0] != "null":
            document.xref_set_key(xref, "ToUnicode", "null")
    content = document.tobytes()
    told = await read("pdf", content)
    assert read.asked == ["page1"] and told.split("seen on a.pdf_page1.png")[1].split("\n[Attachment")[0].strip() == header
    assert "these were not read: 1." in await read("pdf", content, model=None)


def noise(number: int, width: int = 60, height: int = 84) -> bytes:
    """A picture that is like no other."""
    image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, width, height))
    image.clear_with(200)
    image.set_pixel(number, 0, (number, 0, 0))
    return image.tobytes("png")


BULLETS = "Quarter results\nRevenue grew by 12 percent\nWe hired 14 people in Athens"


def slides(*pictures, text: str = BULLETS, place=lambda page, number: page.rect) -> bytes:
    """A page for each of them: the text above this picture, or above all of these."""
    document = fitz.open()
    for number, many in enumerate(pictures):
        page = document.new_page()
        for one in many if isinstance(many, list) else [many]:
            page.insert_image(place(page, number) if len(pictures) else page.rect, stream=one, keep_proportion=False)
        page.insert_text((50, 100), text)
    return document.tobytes()


async def test_a_picture_behind_the_text_of_several_pages_is_a_background(read):
    told = await read("pdf", slides(noise(1), noise(1), [noise(1), noise(2)], noise(3), noise(4)))
    assert read.asked == ["page3", "page4", "page5"], "a picture of its own, above the background or alone, is still read"
    assert told.count("We hired 14 people") == 5 and "not read" not in told


async def test_scans_are_no_backgrounds(read):
    await read("pdf", slides(*[noise(1)] * 3, text="Page 3"))
    assert len(read.asked) == 3, "without a text of its own"
    read.asked.clear()
    await read("pdf", slides(*[noise(1)] * 3, place=lambda page, number: page.rect + (0, -99 * number, 0, 842 - 99 * number)))
    assert len(read.asked) == 3, "one long picture that goes on from page to page"
    read.asked.clear()
    document = fitz.open()
    for number in range(3):  # in ten strips, most of them white on every page
        page = document.new_page()
        for strip in range(10):
            page.insert_image(fitz.Rect(0, strip * 84, 595, strip * 84 + 84), stream=noise(number + 1 if strip > 6 else 0), keep_proportion=False)
        page.insert_text((50, 100), BULLETS)
    await read("pdf", document.tobytes())
    assert len(read.asked) == 3


async def test_a_page_whose_text_was_read_is_not_said_to_be_unread(read):
    told = await read("pdf", slides(noise(1), noise(2), noise(3)), model=None)
    assert "[Only the text of these pages of this PDF was read, not their pictures: 1-3." in told
    assert "these were not read" not in told and "this page was not read" not in told
    assert told.count("We hired 14 people in Athens\n(only the text of this page was read, not its pictures)") == 3


def sparse(claimed: int) -> bytes:
    """A PDF of 350 bytes with one page that says it has so many."""
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count %d>>" % claimed, b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 100 100]>>"]
    out, starts = b"%PDF-1.4\n", []
    for number, content in enumerate(objects, 1):
        starts.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, content)
    table = b"".join(b"%010d 00000 n \n" % start for start in starts)
    return out + (
        b"xref\n0 4\n0000000000 65535 f \n%s%d 1\n0000000000 00001 f \n" % (table, claimed + 10)
        + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (claimed + 11, len(out))
    )


class Loop:
    """How long others had to wait at most."""

    async def __aenter__(self):
        self.longest, self.task = 0, asyncio.create_task(self.watch())
        return self

    async def watch(self) -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(0.01)
            self.longest, last = max(self.longest, time.monotonic() - last), time.monotonic()

    async def __aexit__(self, *args) -> None:
        self.task.cancel()


async def test_a_small_pdf_that_claims_millions_of_pages(read):
    async with Loop() as others:
        pages, note = await file_processor._read_pdf_here(sparse(8_000_000), "a.pdf", None)
    assert len(pages) == 10_000 and others.longest < 0.5
    assert "Of the 8000000 pages of this PDF only the first 10000 were opened. Tell the user that the rest was not read" in note
    assert pages[-1].endswith("(the pages after this one were not read)")


async def test_the_other_mode_has_the_same_limit(read, monkeypatch):
    monkeypatch.setenv("PDF_OCR_MAX_PAGES", "999999999")
    monkeypatch.setattr(pdf_pages, "MOST_PAGES", 3)
    told = await read("pdf", pdf(*["text"] * 5), "llm_ocr")
    assert len(read.asked) == 3 and "Only the first 3 of the 5 pages of this PDF were read." in told


async def test_the_note_of_unread_pages_stays_short(read):
    told = await read("pdf", pdf(*["scan", "text"] * 60), model=None)
    assert "these were not read: 1, 3, 5," in told and ", 39 and 40 more. Tell the user" in told


async def test_no_more_than_two_batches_of_images_wait_for_the_model(read, monkeypatch):
    waiting, most = 0, 0

    async def slow(*args, **kwargs):
        nonlocal waiting, most
        waiting += 1
        most = max(most, waiting)
        await asyncio.sleep(0.3)
        waiting -= 1
        return "seen"

    monkeypatch.setattr(file_processor, "_extract_single_image", slow)
    await asyncio.gather(*(read("pdf", pdf(*["scan"] * 5)) for _ in range(5)))
    assert most == 8


@pytest.mark.parametrize("rotation", [90, 180, 270])
async def test_a_table_on_a_rotated_page(read, rotation):
    told = await read("pdf", pdf("table", rotation=rotation))
    assert "| cell 10 |" in told or "cell 10 | cell 11" in told
    for cell in ("cell 00", "cell 11", "cell 21", "After the table."):
        assert told.count(cell) == 1


# -- its processes --------------------------------------------------------------------------------------------------

@pytest.fixture
async def watched():
    """How many processes were seen at once. ``kills`` is how many of them are killed."""
    class Watched:
        most, kills, over = 0, 0, False

        async def watch(self) -> None:
            while not self.over:
                children = multiprocessing.active_children()
                self.most = max(self.most, len(children))
                for child in children:
                    if self.kills and child.is_alive():
                        self.kills -= 1
                        child.kill()
                await asyncio.sleep(0.002)

    watched = Watched()
    task = asyncio.create_task(watched.watch())
    yield watched
    watched.over = True
    await task


async def test_no_more_than_three_processes_and_none_waits_for_a_model(read, watched, monkeypatch):
    alive = []
    single = asyncio.Event()

    async def slow(image, name, *args, **kwargs):
        alive.append(len(multiprocessing.active_children()) if single.is_set() else 0)
        await asyncio.sleep(0.05)
        return "seen"

    monkeypatch.setattr(file_processor, "_extract_single_image", slow)
    content = pdf("scan", "text", *["scan"] * 5)
    await asyncio.gather(*(read("pdf", content) for _ in range(6)))
    assert watched.most == 3
    single.set()
    await read("pdf", content)
    assert set(alive) == {0} and multiprocessing.active_children() == []


@pytest.mark.parametrize("kills,told_so", [(1, "This is page 1."), (99, "The file 'a.pdf' could not be read. Tell the user")])
async def test_a_process_that_is_killed_does_not_end_the_chat(read, watched, kills, told_so):
    watched.kills = kills
    assert told_so in await read("pdf", pdf("text", "text"))


async def test_a_page_that_takes_too_long_to_draw_is_given_up(read, monkeypatch):
    document = fitz.open(stream=pdf("scan", "scan", "scan"), filetype="pdf")
    shape = document[1].new_shape()
    for radius in range(1, 8000):
        shape.draw_circle((300, 400), radius % 400 + 1)
        shape.finish(color=(1, 0, 0), fill=(0, 1, 0), fill_opacity=0.3)
    shape.commit()
    monkeypatch.setattr(short_process, "SECONDS", 2)
    told = await read("pdf", document.tobytes())
    assert read.asked == ["page1", "page3"] and "these were not read: 2." in told


async def test_a_run_that_is_stopped_leaves_no_process(read):
    task = asyncio.create_task(read("pdf", pdf(*["table"] * 200)))
    while not multiprocessing.active_children():
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert multiprocessing.active_children() == []


async def test_a_page_where_the_process_dies_keeps_its_number(read, monkeypatch):
    """Page 3 ends the process each time, as a page that breaks MuPDF does."""
    monkeypatch.setattr(pdf_pages, "_texts", breaks_at_page_3)
    told = await read("pdf", pdf(*["text"] * 5))
    assert "these were not read: 3." in told
    for number in (1, 2, 4, 5):
        assert f"--- Page {number} ---\nThis is page {number}." in told


real_texts = pdf_pages._texts


def breaks_at_page_3(file_bytes, first, tables):
    for number, made in enumerate(real_texts(file_bytes, first, tables), first):
        if number == 3 > first:
            os._exit(1)
        yield made


def takes(seconds, *made):
    for one in made:
        time.sleep(seconds)
        yield one


def needs_memory(size):
    yield "before"
    yield len(bytearray(size))


async def test_a_file_has_a_limit_of_text_and_what_came_before_is_kept():
    allowance = short_process.Allowance(bytes=3_000)
    assert await short_process.in_short_process(takes, 0, *["x" * 1_000] * 5, allowance=allowance) == (["x" * 1_000] * 2, False)
    assert (await short_process.in_short_process(takes, 0, "y" * 5_000, allowance=allowance)) == ([], False)


async def test_a_file_has_a_deadline_for_all_its_steps_and_processes():
    allowance = short_process.Allowance(seconds=1.5)
    began = time.monotonic()
    made, finished = await short_process.in_short_process(takes, 0.4, *"abcdefghij", allowance=allowance)
    assert 1 <= len(made) < 5 and not finished
    assert await short_process.in_short_process(takes, 0, "a", allowance=allowance) == ([], False)
    assert time.monotonic() - began < 4


async def test_waiting_for_a_turn_takes_nothing_of_the_deadline(monkeypatch):
    monkeypatch.setattr(short_process, "_turns", asyncio.Semaphore(1))
    given = [short_process.Allowance(seconds=60) for _ in range(4)]
    began = time.monotonic()
    made = await asyncio.gather(*(short_process.in_short_process(takes, 0.3, "a", allowance=one) for one in given))
    assert made == [(["a"], True)] * 4
    # One after the other, so together they took no more than the time that has passed, on a slow computer too.
    assert sum(60 - one.seconds for one in given) <= time.monotonic() - began


async def test_a_file_cannot_take_all_the_memory():
    assert await short_process.in_short_process(needs_memory, 100 << 20) == (["before", 100 << 20], True)
    assert (await short_process.in_short_process(needs_memory, 1 << 30))[0] == ["before"]


async def test_a_small_pdf_with_much_text_is_read_up_to_the_limit(read, monkeypatch):
    monkeypatch.setattr(short_process, "MAX_CHARS", 5_000)
    told = await read("pdf", pdf(*["text"] * 100))
    assert "This is page 3." in told and "This is page 90." not in told and "-100. Tell the user" in told


async def test_a_page_has_a_limit_too(read, monkeypatch):
    monkeypatch.setattr(pdf_pages, "_texts", short_pages_only)
    told = await read("pdf", pdf("text", "blank"))
    assert "these were not read: 1." in told


def short_pages_only(*args):
    pdf_pages._MOST_ON_A_PAGE = 100
    return real_texts(*args)


# -- other files ----------------------------------------------------------------------------------------------------

def saved(document) -> bytes:
    content = io.BytesIO()
    document.save(content)
    return content.getvalue()


def word(*paragraphs: str) -> bytes:
    document = docx.Document()
    document.add_heading("Offer", 1)
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    table = document.add_table(2, 2)
    for row in range(2):
        for column in range(2):
            table.cell(row, column).text = f"cell {row}{column}"
    return saved(document)


async def test_word(read):
    told = await read("document", word(GREEK))
    assert "# Offer" in told and GREEK in told and "| cell 00 | cell 01 |" in told


async def test_excel(read):
    book = openpyxl.Workbook()
    book.active.append(["Πόλη", "Sum"])
    book.active.append(["Αθήνα", "=1+1"])
    told = await read("excel", saved(book))
    assert "Πόλη | Sum" in told and "Αθήνα | =1+1" in told


def workbook(rows: int, text: str = "x") -> bytes:
    book = openpyxl.Workbook(write_only=True)
    sheet = book.create_sheet()
    for number in range(1, rows + 1):
        sheet.append([f"row {number}", text])
    return saved(book)


async def kept(read, kind: str, content: bytes) -> tuple[str, list[str]]:
    """What is told of a long file, and its pages."""
    pages = []

    async def keep(path, data):
        pages.extend(json.loads(data))

    read.patch.setattr(storage_dal, "keep_pages", keep)
    return await read(kind, content), pages


async def test_a_large_excel_file_is_read_to_its_end(read):
    """More than the 200,000 characters that other modes read, and with a cell of more than 120."""
    told, pages = await kept(read, "excel", workbook(2_000, "y" * 150 + "END"))
    assert "row 2000 | " + "y" * 150 + "END" in "".join(pages) and "not read" not in told
    assert "truncated" not in "".join(pages)
    old = document_extractor.extract_excel_content(workbook(2_000, "y" * 150 + "END"), "a.xlsx")
    assert "truncated at 200,000 character limit after" in old and "y" * 117 + "..." in old and len(old) < 201_000


async def test_the_limits_of_a_file_keep_its_beginning_and_are_told(read, monkeypatch):
    monkeypatch.setattr(short_process, "MAX_CHARS", 200_000)
    told, pages = await kept(read, "excel", workbook(100_000))
    text = "".join(pages)
    assert "Only the first part of this file was read. Tell the user" in told
    assert "row 5 | x" in text and "row 99999 | x" not in text and text.endswith("[The rest of this file was not read.]")
    assert len(text) < 201_000 and text.count("was not read") == 1


async def test_a_text_of_one_line_keeps_its_beginning_too(read, monkeypatch):
    monkeypatch.setattr(short_process, "MAX_CHARS", 200_000)
    told, pages = await kept(read, "document", word("a word " * 100_000))
    assert "Only the first part of this file was read." in told and len("".join(pages)) > 100_000


async def test_an_excel_file_with_empty_rows_does_not_use_up_its_limit(read):
    book = openpyxl.Workbook()
    book.active["A1"], book.active["A200000"] = "first", "last"
    told = await read("excel", saved(book))
    assert "first" in told and "last" in told and "not read" not in told


async def test_a_long_text_file_is_cut_before_it_is_split_and_that_is_told(read, monkeypatch):
    monkeypatch.setattr(short_process, "MAX_CHARS", 100_000)
    told, pages = await kept(read, "text", b"line\n" * 50_000)
    assert "Only the first part of this file was read. Tell the user" in told
    assert 100_000 <= len("".join(pages)) < 100_100 and pages[-1].endswith("[The rest of this file was not read.]")


async def test_the_server_works_on_while_a_long_text_is_split(read):
    longest, last, over = 0, time.monotonic(), False

    async def others():
        nonlocal longest, last
        while not over:
            await asyncio.sleep(0.01)
            longest, last = max(longest, time.monotonic() - last), time.monotonic()

    task = asyncio.create_task(others())
    _, pages = await kept(read, "text", b"\n" * 8_000_000)
    over = True
    await task
    assert len("".join(pages)) == 8_000_000 and longest < 0.5


async def test_word_with_its_header_and_footer(read):
    document = docx.Document(io.BytesIO(word(GREEK)))
    section = document.sections[0]
    section.header.paragraphs[0].text = "Contract\t4711"
    section.header.add_table(1, 1, 99).cell(0, 0).text = "in a table"
    section.footer.paragraphs[0].text = "Valid until May"
    told = await read("document", saved(document))
    assert told.index("Contract 4711") < told.index("in a table") < told.index(GREEK) < told.index("Valid until May")


async def test_pictures_in_word_are_told_and_are_no_text(read):
    document = docx.Document(io.BytesIO(word(GREEK)))
    document.add_picture(io.BytesIO(picture()))
    told = await read("document", saved(document))
    assert GREEK in told and "data:image" not in told
    assert "This file has 1 picture or drawing that was not read." in told
    assert "was not read" not in await read("document", word(GREEK))


async def test_pictures_in_powerpoint_are_told(read):
    show = pptx.Presentation()
    slide = show.slides.add_slide(show.slide_layouts[5])
    slide.shapes.title.text = "Our sales"
    for _ in range(2):
        slide.shapes.add_picture(io.BytesIO(picture()), 0, 0)
    told = await read("powerpoint", saved(show))
    assert "Our sales" in told and "This file has 2 pictures or drawings that were not read." in told


async def test_pictures_in_excel_are_told_also_when_the_file_is_cut(read, monkeypatch):
    from openpyxl.drawing.image import Image

    book = openpyxl.Workbook()
    book.active.append(["cell A1"])
    for number in range(3):
        book.active.append(["y" * 30_000])
        book.active.add_image(Image(io.BytesIO(noise(number))), f"C{number + 5}")
    content = saved(book)
    pictures, cut = "This file has 3 pictures or drawings that were not read.", "Only the first part of this file was read."
    told, _ = await kept(read, "excel", content)
    assert pictures in told and cut not in told
    monkeypatch.setattr(short_process, "MAX_CHARS", 60_000)  # it comes to its end, and is cut then
    told, _ = await kept(read, "excel", content)
    assert told.index(cut) < told.index(pictures) < told.index("cell A1")


def only_a_picture(kind: str) -> bytes:
    if kind == "document":
        document = docx.Document()
        document.add_picture(io.BytesIO(picture()))
        return saved(document)
    show = pptx.Presentation()
    show.slides.add_slide(show.slide_layouts[6]).shapes.add_picture(io.BytesIO(picture()), 0, 0)
    return saved(show)


async def test_a_web_page_without_the_data_of_its_pictures(read):
    told = await read("text", b"<p>Hello</p><img alt='A red car' src='data:image/png;base64,AAAA'>", mime="text/html")
    assert "Hello" in told and "A red car" in told and "data:image" not in told and "1 picture or drawing" in told


def stuffed(content: bytes) -> bytes:
    """A good Office file with one entry more, with which it is too large when it is unpacked."""
    packed = io.BytesIO(content)
    with zipfile.ZipFile(packed, "a", zipfile.ZIP_DEFLATED) as archive:
        with archive.open("docProps/more.bin", "w", force_zip64=True) as entry:
            for _ in range(201):
                entry.write(bytes(1024 * 1024))
    return packed.getvalue()


@pytest.mark.parametrize("kind", ["document", "excel"])
async def test_a_good_file_that_unpacks_to_too_much_is_not_opened(read, kind):
    good = word(GREEK) if kind == "document" else workbook(3)
    assert "could not be read" not in await read(kind, good)
    assert f"The file 'a.{kind}' could not be read. Tell the user" in await read(kind, stuffed(good))


async def test_powerpoint_with_its_slides_as_pages(read):
    show = pptx.Presentation()
    for number in (1, 2):
        slide = show.slides.add_slide(show.slide_layouts[5])
        slide.shapes.title.text = f"Title {number}"
        group = slide.shapes.add_group_shape()
        group.shapes.add_textbox(0, 0, 9, 9).text_frame.text = f"grouped {number}"
    told = await read("powerpoint", saved(show))
    first, second = told.split("--- Page 2 ---")
    assert "Title 1" in first and "grouped 1" in first and "Title 2" in second and "grouped 2" in second


@pytest.mark.parametrize("mode", ["auto", "pymupdf", "markitdown", "llm_ocr", "paddleocr"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1253"])
async def test_text_in_every_mode(read, mode, encoding):
    for mime in ("text/plain", "text/csv", "text/markdown"):
        told = await read("text", GREEK.encode(encoding), mode, mime=mime)
        assert f"]:\n{GREEK}\n" in told


async def test_the_tools_for_office_files_are_not_named_for_a_text(read):
    line = "[The tools for Word, Excel, PowerPoint and PDF files know"
    assert line not in await read("text", b"Hello", mime="text/plain") and line in await read("document", word(GREEK))


@pytest.mark.parametrize("name,mime", [("a.html", "text/html"), ("a.csv", "text/csv"), ("a.pdf", "application/pdf")])
async def test_no_storage_hears_that_a_text_is_a_web_page(read, monkeypatch, name, mime):
    stored = []

    async def store(data, name, mime, folder):
        stored.append(mime)
        return {"path": f"{folder}/{'a' * 32}_{name}", "signed_url": "https://x.example/a"}

    monkeypatch.setattr(storage_dal, "upload_file", store)
    kept = await file_processor.upload_file_only(b"x", name, mime, folder="people/ann")
    assert stored == ["application/pdf" if name == "a.pdf" else "text/plain"] and kept.mime_type == mime


async def test_text_of_western_europe(read):
    assert "Müller, café" in await read("text", "Müller, café".encode("cp1252"))


@pytest.mark.parametrize("text,encoding", [
    ("Müller, café. ", "cp1252"), (f"{GREEK} ", "cp1253"), (f"{GREEK} café".replace("é", "e"), "cp1253"), (f"a{GREEK}", "utf-8"), ("naïve ", "utf-8"),
])
@pytest.mark.parametrize("before", [0, 99_999, 100_000, 1_000_001])
def test_the_encoding_is_known_wherever_the_first_letter_is_that_is_not_ascii(text, encoding, before):
    whole = "x" * before + text * 20_000
    assert office_text.decode(whole.encode(encoding)) == whole


async def test_a_large_text_in_an_old_encoding_takes_little_memory():
    data = b"a\xe1" * 1_500_000
    tracemalloc.start()
    try:
        text, _ = await office_text.read_text_file(data, "text/plain")
        assert len(text) == 3_000_000 and tracemalloc.get_traced_memory()[1] < 6 * len(data)
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("encoding", ["utf-8", "cp1253", "iso-8859-7"])
async def test_a_web_page_without_its_scripts(read, encoding):
    page = f"<html><head><meta charset='{encoding}'><script>steal()</script></head><body><h1>Άρθρο</h1><p>{GREEK}</p></body></html>"
    told = await read("text", page.encode(encoding), mime="text/html")
    assert "# Άρθρο" in told and GREEK in told and "steal" not in told


async def test_a_word_file_opens_nothing_outside_of_it(read, tmp_path):
    (tmp_path / "secret.png").write_bytes(b"secret of the server")
    document = docx.Document()
    document.add_paragraph("Text").add_run().add_picture(io.BytesIO(picture()))
    plain, changed = io.BytesIO(saved(document)), io.BytesIO()
    with zipfile.ZipFile(plain) as source, zipfile.ZipFile(changed, "w") as target:
        for entry in source.infolist():
            data = source.read(entry)
            if entry.filename == "word/document.xml":
                data = data.replace(b"r:embed=", b"r:link=")
            if entry.filename == "word/_rels/document.xml.rels":
                data = data.replace(b'Target="media/image1.png"', f'Target="file://{tmp_path}/secret.png" TargetMode="External"'.encode())
            target.writestr(entry.filename, data)
    told = await read("document", changed.getvalue())
    assert "c2VjcmV0" not in told and "secret of" not in told  # nor as base64


def bomb() -> bytes:
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        with archive.open("word/document.xml", "w", force_zip64=True) as entry:
            for _ in range(201):
                entry.write(bytes(1024 * 1024))
    return packed.getvalue()


OLD = bytes.fromhex("d0cf11e0a1b11ae1") + bytes(600)
LOCKED = pdf("text")


@pytest.mark.parametrize("kind,content", [
    ("document", OLD), ("powerpoint", OLD), ("excel", OLD), ("document", b"PK broken"), ("pdf", b"no pdf"), ("text", picture()),
    ("text", b""), ("document", None), ("pdf", None), ("text", None), ("excel", b"PK broken"), ("document", "bomb"), ("excel", "bomb"), ("powerpoint", "bomb"),
    ("pdf", "locked"), ("document", "picture"), ("powerpoint", "picture"),
])
async def test_a_file_that_cannot_be_read_is_told(read, kind, content):
    if content == "bomb":
        content = bomb()
        assert len(content) < 1024 * 1024
    if content == "picture":
        content = only_a_picture(kind)
    if content == "locked":
        content = fitz.open(stream=LOCKED, filetype="pdf").tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    told = await read(kind, content)
    assert f"The file 'a.{kind}' could not be read. Tell the user" in told and read.asked == []


# -- the other modes, and what may be uploaded ----------------------------------------------------------------------

@pytest.mark.parametrize("mode,model,expected", [
    ("auto", True, {"pdf_ocr_mode": "auto", "llm_model": "m", "llm_api_key": "k", "llm_model_type": "ocr", "llm_api_base": "b"}),
    ("llm_ocr", True, {"pdf_ocr_mode": "llm_ocr", "llm_model": "m", "llm_api_key": "k", "llm_model_type": "ocr", "llm_api_base": "b"}),
    ("auto", False, {"pdf_ocr_mode": "auto"}), ("llm_ocr", False, {"pdf_ocr_mode": "pymupdf"}),
    ("markitdown", True, {"pdf_ocr_mode": "markitdown"}), (None, True, {"pdf_ocr_mode": "pymupdf"}), ("new", True, {"pdf_ocr_mode": "pymupdf"}),
])
async def test_how_each_mode_reads(monkeypatch, mode, model, expected):
    async def resolve():
        return pdf_policy.ResolvedOcrLlm(model="m", api_key="k", model_type="ocr", api_base="b") if model else None

    monkeypatch.setattr(pdf_policy, "resolve_llm_for_ocr", resolve)
    assert await pdf_policy.reading_options(mode) == expected | {"room": Room()}


async def test_other_modes_are_not_told_of_a_file_that_they_could_not_read(read):
    assert "could not be read" not in await read("document", b"x", "pymupdf")


@pytest.mark.parametrize("name,sent,mime", [
    ("a.csv", "application/vnd.ms-excel", "text/csv"), ("a.csv", "text/csv", "text/csv"), ("a.MD", "", "text/markdown"),
    ("a.md", "application/octet-stream", "text/markdown"), ("a.txt", "text/plain; charset=utf-8", "text/plain"),
    ("a.html", "text/html", "text/html"), ("a.htm", "text/html", "text/html"), ("a.xls", "application/vnd.ms-excel", "application/vnd.ms-excel"),
])
def test_a_text_file_is_known_by_its_name(name, sent, mime):
    validate_file(name, sent, 1)
    assert type_of(name, sent) == mime


@pytest.mark.parametrize("name,sent", [
    ("a.exe", "application/octet-stream"), ("a.exe", "text/plain"), ("a.exe", ""), ("a.txt.exe", "text/plain"), ("a.js", "text/javascript"),
    ("a.svg", "image/svg+xml"), ("a.xml", "text/xml"), ("a", "text/plain"),
])
async def test_other_files_are_refused(client, name, sent):
    with pytest.raises(ValueError):
        validate_file(name, sent, 1)
    answer = await client.post("/attachments/upload", files={"file": (name, b"x", sent)})
    assert answer.status_code == 400


@pytest.mark.parametrize("name,sent,taken", [
    ("a.md", "application/octet-stream", True), ("a.csv", "text/comma-separated-values", True), ("a.log", "text/plain", False),
    ("a.exe", "application/x-msdownload", False),
])
async def test_a_bot_takes_the_same_files(read, monkeypatch, name, sent, taken):
    import httpx

    from app.dal import storage_dal
    from app.features.channels.attachment_fetcher import fetch_telegram_attachments

    async def store(data, name, mime, folder):
        return {"path": f"{folder}/{'a' * 32}_{name}", "signed_url": "https://x.example/a"}

    def answer(request):
        if "getFile" in request.url.path:
            return httpx.Response(200, json={"result": {"file_path": "d/1"}})
        return httpx.Response(200, content=GREEK.encode("cp1253"))

    real = httpx.AsyncClient
    monkeypatch.setattr(storage_dal, "upload_file", store)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer)))
    message = {"document": {"file_id": "f", "file_name": name, "mime_type": sent}}
    got = await fetch_telegram_attachments("1:a", message, folder="channels/c-1")
    assert [(a["file_type"], a["extracted_text"]) for a in got] == ([("text", GREEK)] if taken else [])


async def test_a_web_page_is_never_shown_as_one(client, monkeypatch, tmp_path, fake_db):
    for key, value in {"SUPABASE_URL": "http://supabase-gateway:8000", "JWT_SECRET": "s" * 32, "FILE_STORAGE_DIR": str(tmp_path / "files"),
                       "SHARED_FILES_DIR": str(tmp_path / "shared"), "WEBHOOK_BASE_URL": "https://omen.example/api"}.items():
        monkeypatch.setenv(key, value)
    sent = await client.post("/attachments/upload", files={"file": ("a.html", b"<script>1</script>", "text/html")})
    attachment = sent.json()["attachment"]
    assert (attachment["file_type"], attachment["mime_type"]) == ("text", "text/html")
    page = await client.get(attachment["file_url"].removeprefix("https://omen.example/api"))
    assert page.status_code == 200 and page.headers["content-disposition"].startswith("attachment")
    assert "sandbox" in page.headers["content-security-policy"] and page.headers["x-content-type-options"] == "nosniff"
