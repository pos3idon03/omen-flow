"""A model reads each page of a PDF, which costs money. So it reads only the first ones, and the agent is told."""

import asyncio

import fitz
import pytest

from app.features.channels import file_processor


def pdf(pages: int, size: tuple[float, float] = (595, 842), circles: int = 0) -> bytes:
    document = fitz.open()
    for _ in range(pages):
        page = document.new_page(width=size[0], height=size[1])
        for radius in range(1, circles + 1):
            page.draw_circle((300, 400), radius % 400 + 1, color=(1, 0, 0), fill=(0, 1, 0), fill_opacity=0.3)
    return document.tobytes()


@pytest.fixture
def read(monkeypatch):
    """Let a model that sees read a PDF. Returns the text for the agent, and the images that the model was given."""
    seen = []

    async def sees(image, name, *args, **kwargs):
        seen.append(image)
        return f"text {len(seen)}"

    async def not_shared(*args):
        return None

    monkeypatch.setattr(file_processor, "_extract_single_image", sees)
    monkeypatch.setattr(file_processor, "_share", not_shared)

    async def run(content: bytes) -> tuple[str, list[bytes]]:
        async def stored(path):
            return content

        monkeypatch.setattr(file_processor, "_get_file_bytes", stored)
        attachment = {"file_type": "pdf", "original_name": "a.pdf", "storage_path": "people/ann/pdf/a.pdf"}
        done = await file_processor.process_raw_attachment(attachment, pdf_ocr_mode="llm_ocr", llm_model="m")
        return done["extracted_text"], seen

    return run


async def test_a_short_one_is_read_whole_and_nothing_is_added(read, monkeypatch):
    monkeypatch.setenv("PDF_OCR_MAX_PAGES", "2")
    text, seen = await read(pdf(2))
    assert text == "--- Page 1 ---\ntext 1\n\n--- Page 2 ---\ntext 2"
    image = fitz.Pixmap(seen[0])
    assert (image.width, image.height) == (1240, 1755)  # A4 with 150 dots per inch


async def test_of_a_long_one_only_the_first_pages_and_it_says_so(read, monkeypatch):
    monkeypatch.setenv("PDF_OCR_MAX_PAGES", "2")
    text, seen = await read(pdf(5))
    assert len(seen) == 2 and "Page 2 ---\ntext 2" in text and "Page 3 ---" not in text
    assert text.startswith("[Only the first 2 of the 5 pages of this PDF were read.")


@pytest.mark.parametrize("value", [None, "many"])
async def test_the_limit_is_fifty(read, monkeypatch, value):
    monkeypatch.delenv("PDF_OCR_MAX_PAGES", raising=False)
    if value:
        monkeypatch.setenv("PDF_OCR_MAX_PAGES", value)
    text, seen = await read(pdf(51))
    assert len(seen) == 50 and "first 50 of the 51 pages" in text


async def test_a_huge_page_becomes_an_image_of_a_safe_size(read):
    _, [image] = await read(pdf(1, size=(14400, 7200)))
    image = fitz.Pixmap(image)
    assert (image.width, image.height) == (2000, 1000)


async def test_others_are_served_while_a_page_is_drawn(read):
    """Drawing holds Python's lock, so a thread would not do. This page takes about two seconds."""
    content = pdf(1, circles=800)
    turns = 0

    async def others():
        nonlocal turns
        while True:
            await asyncio.sleep(0.01)
            turns += 1

    task = asyncio.create_task(others())
    _, seen = await read(content)
    task.cancel()
    assert len(seen) == 1 and turns > 20


async def test_one_that_is_broken_gives_no_text(read):
    assert await read(b"no pdf") == (None, [])


async def test_the_model_is_asked_about_one_page_at_a_time_and_a_failure_is_no_empty_page(read, monkeypatch):
    at_work, most = 0, 0
    answers = iter(["words", None, "", RuntimeError("no")])

    async def sees(*args, **kwargs):
        nonlocal at_work, most
        at_work += 1
        most = max(most, at_work)
        await asyncio.sleep(0.01)
        at_work -= 1
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(file_processor, "_extract_single_image", sees)
    text, _ = await read(pdf(4))
    assert most == 1
    assert [page.split("\n")[1] for page in text.split("\n\n")] == [
        "words", "(extraction failed)", "(no text extracted)", "(extraction failed)",
    ]
