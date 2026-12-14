"""The agent that comes with the app: everybody can chat before anybody has made an agent or a workflow."""

import io
import re

import docx
import pymupdf
from playwright.sync_api import expect

from app import Api, tag
from outside import call, model_says, records, release, text
from people import someone
from stack import CHAT
from test_documents import TYPES, attach, word

GENERAL_ASSISTANT = "00000000-0000-4000-8000-000000000001"
THREAD = re.compile(r"/threads/[0-9a-f-]{36}$")


def given(asked: dict) -> str:
    """What the model got after the system prompt. Only for Gemini is it all in one message."""
    return "\n".join(message["text"] for message in asked["messages"][1:])


def test_a_person_without_any_grant_asks_with_a_file_and_goes_on(workshop, screen):
    first, second, secret = tag(), tag(), tag()
    model_says(first, text(f"Read {first}."))
    model_says(second, text(f"Went on {second}."))
    page = screen(someone("Viewer"), CHAT, size=(390, 844), has_touch=True)

    attach(page, {"name": f"{first}.docx", "mimeType": TYPES["docx"][1], "buffer": word(secret)})
    page.get_by_label("Message").fill(f"What is in the file? {first}")
    page.get_by_role("button", name="Send").click()

    expect(page).to_have_url(THREAD)
    expect(page.get_by_text(f"Read {first}.")).to_be_visible(timeout=60_000)
    assert records("model", "agent", first, secret), "The assistant never saw the text of the file"

    thread = page.url
    page.reload()
    expect(page.get_by_text(f"Read {first}.")).to_be_visible()
    page.get_by_label("Message").fill(f"And then? {second}")
    page.get_by_role("button", name="Send").click()
    expect(page.get_by_text(f"Went on {second}.")).to_be_visible(timeout=60_000)
    assert page.url == thread
    assert records("model", "agent", first, second), "The assistant does not know what was said before"

    page.get_by_role("button", name="New thread").click()
    expect(page.get_by_label("Message")).to_be_focused()
    expect(page.get_by_label("Message")).to_have_value("")


def test_it_searches_the_web_without_asking_a_reviewer(workshop, screen):
    note = tag()
    model_says(note, call("searxng_search", query=note), text(f"Looked up {note}."))
    page = screen(someone("Viewer"), CHAT)
    page.get_by_label("Message").fill(f"Look up {note}")
    page.get_by_role("button", name="Send").click()
    expect(page.get_by_text(f"Looked up {note}.")).to_be_visible(timeout=60_000)


def test_it_can_be_changed_but_not_deleted(workshop):
    workshop.api.delete(f"/agents/{GENERAL_ASSISTANT}", expect=409)
    assert Api(someone("Viewer")).get(f"/agents/{GENERAL_ASSISTANT}")["name"] == "General Assistant"


def test_a_greeting_is_answered_once_without_any_tool(workshop, screen):
    note = tag()
    model_says(note, text(f"Hello {note}."))
    page = screen(someone("Viewer"), CHAT)
    page.get_by_label("Message").fill(f"hi {note}")
    page.get_by_role("button", name="Send").click()
    expect(page.get_by_text("Completed in")).to_be_visible(timeout=60_000)
    expect(page.get_by_text(f"Hello {note}.", exact=True)).to_have_count(1)
    assert len(records("model", "agent", note)) == 1


def page_of(document: pymupdf.Document, said: str, *, scanned: bool = False) -> None:
    """A page with this text, or with a picture of it."""
    page = document.new_page()
    if not scanned:
        page.insert_htmlbox(page.rect + (50, 50, -50, -50), said)
        return
    paper = pymupdf.open()
    page_of(paper, said)
    page.insert_image(page.rect, stream=paper[0].get_pixmap(dpi=72).tobytes("png"))


def ask(page, question: str, answer: str, *files: dict) -> None:
    if files:
        attach(page, *files)
    page.get_by_label("Message").fill(question)
    page.get_by_role("button", name="Send").click()
    expect(page.get_by_text(answer)).to_be_visible(timeout=120_000)


def scans_read() -> int:
    return len(records("model", "agent", "Extract ALL text from this document image"))


def test_the_model_is_paid_only_for_the_scanned_pages_of_a_pdf(workshop, screen):
    note, greek, document = tag(), f"Μισθωτήριο συμβόλαιο {tag()}", pymupdf.open()
    filler = " Ο ενοικιαστής πληρώνει το ενοίκιο την πρώτη ημέρα κάθε μήνα." * 4
    page_of(document, greek + filler)
    page_of(document, "Signed by hand", scanned=True)
    page_of(document, f"Last {note}{filler}")
    model_says("Extract ALL text from this document image", text(f"Scan {note}"))
    model_says(note, text(f"Read {note}."))
    before = scans_read()
    page = screen(someone("Viewer"), CHAT)
    ask(page, f"What does it say? {note}", f"Read {note}.",
        {"name": f"{note}.pdf", "mimeType": TYPES["pdf"][1], "buffer": document.tobytes(garbage=3, deflate=True)})

    assert scans_read() - before == 1
    [asked] = records("model", "agent", f"What does it say? {note}")
    said = given(asked)
    assert greek in said and f"--- Page 2 ---\nScan {note}" in said and f"Last {note}" in said


def test_of_many_scanned_pages_only_the_first_are_read_and_it_is_told_so(workshop, screen):
    note, document = tag(), pymupdf.open()
    for number in range(1, 53):
        page_of(document, f"Page {number}", scanned=True)
    model_says(note, text(f"Read {note}."))
    before = scans_read()
    page = screen(someone("Viewer"), CHAT)
    ask(page, f"What does it say? {note}", f"Read {note}.",
        {"name": f"{note}.pdf", "mimeType": TYPES["pdf"][1], "buffer": document.tobytes(garbage=3, deflate=True)})
    assert scans_read() - before == 50
    [asked] = records("model", "agent", f"What does it say? {note}")
    assert "51" in given(asked) and "not read" in given(asked)


def test_a_long_pdf_is_opened_where_the_question_needs_it_also_after_a_reload(workshop, screen):
    first, second, deep, document = tag(), tag(), tag(), pymupdf.open()
    for number in range(1, 301):
        said = f"Η εγγύηση είναι {deep}. " if number == 280 else f"Nothing on page {number}. "
        page_of(document, said + "This line only makes the page longer. " * 8)
    where = {"find": r"read_attached_document\(document='([^']+)'"}
    model_says(first, call("read_attached_document", document=where, start_page=280), text(f"Found {first}."))
    model_says(second, call("search_attached_document", document=where, words="ΕΓΓΥΗΣΗ"), text(f"Again {second}."))
    before = scans_read()
    page = screen(someone("Viewer"), CHAT)
    ask(page, f"What is on page 280? {first}", f"Found {first}.",
        {"name": f"{first}.pdf", "mimeType": TYPES["pdf"][1], "buffer": document.tobytes(garbage=3, deflate=True)})
    assert scans_read() == before
    start, end = records("model", "agent", first)
    assert all(deep not in m["text"] for m in start["messages"]), "The whole document was in the message"
    assert deep in end["messages"][-1]["text"]

    page.reload()
    ask(page, f"And the guarantee? {second}", f"Again {second}.")
    found = records("model", "agent", second)[-1]["messages"][-1]
    assert found["role"] == "tool" and "Page 280" in found["text"] and deep in found["text"]


def test_a_table_in_word_and_a_greek_csv_of_windows_are_read(workshop, screen):
    note, cell = tag(), tag()
    document, file = docx.Document(), io.BytesIO()
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Ενοίκιο", cell
    document.save(file)
    model_says(note, text(f"Read {note}."))
    page = screen(someone("Viewer"), CHAT)
    ask(page, f"Compare them {note}", f"Read {note}.",
        {"name": f"{note}.docx", "mimeType": TYPES["docx"][1], "buffer": file.getvalue()},
        {"name": f"{note}.csv", "mimeType": "application/vnd.ms-excel", "buffer": "Πόλη;Τιμή\nΑθήνα;500".encode("cp1253")})
    assert records("model", "agent", note, "Ενοίκιο", cell, "Αθήνα;500")


def test_a_file_that_was_refused_is_not_forgotten(workshop, screen):
    note = tag()
    model_says(note, text(f"Answer {note}."))
    page = screen(someone("Viewer"), CHAT, size=(390, 844), has_touch=True)
    page.get_by_label("Message").fill(f"Look at this {note}")
    attach(page, {"name": "virus.exe", "mimeType": "application/x-msdownload", "buffer": b"MZ"})
    expect(page.get_by_text("virus.exe was not attached")).to_be_visible()
    expect(page.get_by_role("button", name="Send")).to_be_disabled()
    page.get_by_role("button", name="Remove virus.exe").click()
    page.get_by_role("button", name="Send").click()
    expect(page.get_by_text(f"Answer {note}.")).to_be_visible(timeout=60_000)


def test_a_stamped_scan_and_a_small_receipt_are_read_by_the_model(workshop, screen):
    """The text on the page is real in the one, and there is none in the other: neither may hide the picture."""
    note, stamp, document = tag(), f"Αριθμός πρωτοκόλλου {tag()}. " + "Ακριβές αντίγραφο από το επίσημο αρχείο. " * 4, pymupdf.open()
    page_of(document, "A contract", scanned=True)
    document[0].insert_htmlbox(pymupdf.Rect(50, 20, 550, 90), stamp)
    paper = pymupdf.open()
    page_of(paper, "Total 12,50")
    receipt = document.new_page()
    receipt.insert_image(pymupdf.Rect(200, 200, 400, 480), stream=paper[0].get_pixmap(dpi=72).tobytes("png"))
    model_says("Extract ALL text from this document image", text(f"Scan {note}"))
    model_says(note, text(f"Read {note}."))
    before = scans_read()
    page = screen(someone("Viewer"), CHAT)
    ask(page, f"What does it say? {note}", f"Read {note}.",
        {"name": f"{note}.pdf", "mimeType": TYPES["pdf"][1], "buffer": document.tobytes(garbage=3, deflate=True)})

    assert scans_read() - before == 2
    [asked] = records("model", "agent", f"What does it say? {note}")
    assert given(asked).count(f"Scan {note}") == 2


def test_the_chat_says_that_it_reads_a_file_before_the_answer_comes(workshop, screen):
    note, document = tag(), pymupdf.open()
    page_of(document, "A contract", scanned=True)
    model_says("Extract ALL text from this document image", text(f"Scan {note}", hold=note))
    model_says(note, text(f"Read {note}."))
    page = screen(someone("Viewer"), CHAT, size=(390, 844), has_touch=True)
    attach(page, {"name": f"{note}.pdf", "mimeType": TYPES["pdf"][1], "buffer": document.tobytes(garbage=3, deflate=True)})
    page.get_by_label("Message").fill(f"What does it say? {note}")
    page.get_by_role("button", name="Send").click()
    try:
        expect(page.get_by_text("Automatic")).to_be_visible(timeout=30_000)
        expect(page).to_have_url(THREAD)
    finally:
        release(note)
    expect(page.get_by_text(f"Read {note}.")).to_be_visible(timeout=60_000)
    expect(page.get_by_text("Automatic")).to_have_count(0)
