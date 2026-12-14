"""The agent that comes with the app: everybody can chat before anybody has made an agent or a workflow."""

import re

import pymupdf
from playwright.sync_api import expect

from app import Api, tag
from outside import call, model_says, records, text
from people import someone
from stack import CHAT
from test_documents import TYPES, attach, read, word

GENERAL_ASSISTANT = "00000000-0000-4000-8000-000000000001"
THREAD = re.compile(r"/threads/[0-9a-f-]{36}$")


def test_a_person_without_any_grant_asks_with_a_file_and_goes_on(workshop, screen):
    first, second, secret = tag(), tag(), tag()
    model_says(first, read(f"{first}.docx"), text(f"Read {first}."))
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


def test_of_a_long_pdf_only_the_first_pages_are_read_and_it_is_told_so(workshop, screen):
    """Each page is a paid call of the model, and the pages are drawn in a process of their own."""
    note, document = tag(), pymupdf.open()
    for number in range(52):
        document.new_page().insert_text((72, 72), f"Page {number}")
    model_says(note, text(f"Read {note}."))
    page = screen(someone("Viewer"), CHAT)
    attach(page, {"name": f"{note}.pdf", "mimeType": TYPES["pdf"][1], "buffer": document.tobytes()})
    page.get_by_label("Message").fill(f"What does it say? {note}")
    page.get_by_role("button", name="Send").click()
    expect(page.get_by_text(f"Read {note}.")).to_be_visible(timeout=90_000)
    assert records("model", "agent", note, "Only the first 50 of the 52 pages", "--- Page 50 ---", "Done by the stand-in model.")
    assert not records("model", "agent", note, "--- Page 51 ---")
