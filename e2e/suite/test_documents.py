"""Documents that a person attaches, and documents that an agent makes."""

import io
import zipfile

import docx
import httpx
import openpyxl
import pymupdf
import pytest
from playwright.sync_api import Page, expect

from app import Api, tag
from outside import call, model_says, records, text, transfers
from people import someone
from stack import BUILDER, CHAT, sql, wait_until

SLOW = 60_000


def word(said: str) -> bytes:
    document, file = docx.Document(), io.BytesIO()
    document.add_paragraph(said)
    document.save(file)
    return file.getvalue()


def excel(said: str) -> bytes:
    book, file = openpyxl.Workbook(), io.BytesIO()
    book.active.append(["Item", said])
    book.save(file)
    return file.getvalue()


def pdf(said: str) -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), said)
    return document.tobytes()


OFFICE = "application/vnd.openxmlformats-officedocument"
TYPES = {
    "docx": (word, f"{OFFICE}.wordprocessingml.document"),
    "xlsx": (excel, f"{OFFICE}.spreadsheetml.sheet"),
    "pdf": (pdf, "application/pdf"),
}


def attach(page: Page, *files: dict) -> None:
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Attach").click()
    chooser.value.set_files(list(files))


def read(name: str) -> dict:
    """The model reads the document with this name, whose id stands in the message."""
    return call("read_document_pages", document_id={"find": rf"'{name}' uploaded.{{1,40}}document_id: (\w+)"}, start_page=1)


def test_the_agent_gets_the_text_of_the_files_also_after_an_approval(workshop, screen, user):
    note, reviewer = tag(), Api(someone("Viewer"))
    secrets = {kind: tag() for kind in (*TYPES, "removed")}
    workflow = workshop.workflow(skills=[workshop.bank], guard=workshop.reviewers(reviewer.person))
    model_says(
        note, call("send_money", to="Anna", amount=50, note=note), read(f"{note}.docx"), read(f"{note}.pdf"),
        text(f"Read all of {note}."),
    )
    page = screen(user, CHAT, f"/position/{workshop.position(workflows=[workflow])}")
    files = [
        {"name": f"{note}.{kind}", "mimeType": mime, "buffer": make(secrets[kind])}
        for kind, (make, mime) in TYPES.items()
    ]
    attach(page, *files, {"name": "removed.docx", "mimeType": TYPES["docx"][1], "buffer": word(secrets["removed"])})
    page.get_by_role("button", name="Remove removed.docx").click()
    page.get_by_label("Message").fill(f"Pay and read {note}")
    page.get_by_role("button", name="Send").click()

    expect(page.get_by_role("group", name="Waiting for a reviewer")).to_be_visible(timeout=SLOW)
    approval = wait_until(lambda: reviewer.get("/approvals/categorised")["to_give"], "the reviewer is asked")[0]
    reviewer.resolve(approval["id"], "approved")

    expect(page.get_by_text(f"Read all of {note}.")).to_be_visible(timeout=SLOW)
    assert len(transfers(note)) == 1
    for kind in TYPES:
        assert records("model", "agent", note, secrets[kind]), f"The agent never saw the text of the {kind} file"
    assert records("model", "agent", secrets["removed"]) == records("model", "agent", "removed.docx") == []


def test_a_kind_of_file_that_the_app_cannot_read_is_refused_at_once(screen, workshop, user):
    page = screen(user, CHAT, f"/position/{workshop.position(workflows=[workshop.workflow()])}")
    with page.expect_response("**/attachments/upload*") as answer:
        attach(page, {"name": "virus.exe", "mimeType": "application/x-msdownload", "buffer": b"MZ"})
    assert answer.value.status == 400
    expect(page.get_by_role("button", name="Remove virus.exe")).to_be_visible()


def test_an_agent_makes_office_files_and_reads_them_again(workshop, as_user):
    note = tag()
    said = {kind: f"{kind}{note}" for kind in ("docx", "xlsx", "pptx")}
    kinds = ("word_toolkit", "excel_toolkit", "powerpoint_toolkit", "pdf_toolkit", "markitdown_toolkit")
    files = ("docx", "xlsx", "pptx", "pdf")
    model_says(
        note,
        call("word_create_document", filename=f"{note}.docx", title="Report",
             sections=[{"heading": "Summary", "content": said["docx"]}]),
        call("excel_create_workbook", filename=f"{note}.xlsx",
             sheets=[{"name": "Data", "headers": ["Item", "Price"], "data": [{"Item": said["xlsx"], "Price": 3}]}]),
        call("powerpoint_create_deck_from_outline", filename=f"{note}.pptx",
             outline=[{"title": said["pptx"], "bullets": ["One", "Two"]}]),
        call("pdf_convert_file_to_pdf", filename=f"{note}.docx"),
        *(call("markitdown_convert_to_markdown", uri=f"file:///workdir/{note}.{kind}") for kind in files),
        text(f"Made all of {note}."),
    )
    workflow = workshop.workflow(skills=[workshop.tools[k] for k in kinds])

    run = as_user.start(workflow, f"Make the files {note}")
    run.finished(limit=90)

    assert run.answer() == f"Made all of {note}."
    results = [m["text"] for m in records("model", "agent", note)[-1]["messages"] if m["role"] == "tool"]
    assert len(results) == 8, results
    for result, expected in zip(results[4:], (*said.values(), said["docx"]), strict=True):
        assert expected in result


def shown_in(file: bytes, kind: str) -> str:
    """The text of an exported document, opened as a program of its kind opens it."""
    if kind == "docx":
        return "\n".join(paragraph.text for paragraph in docx.Document(io.BytesIO(file)).paragraphs)
    if kind == "pdf":
        return "\n".join(page.get_text() for page in pymupdf.open(stream=file, filetype="pdf"))
    if kind == "pptx":
        with zipfile.ZipFile(io.BytesIO(file)) as slides:
            return "\n".join(slides.read(name).decode() for name in slides.namelist() if name.startswith("ppt/slides/slide"))
    return file.decode()


def test_an_answer_is_exported_in_each_format(workshop, as_user):
    """With the programs of the image, which the tests of the backend do not have."""
    note = tag()
    model_says(note, text(f"# Report\n\nAll about **{note}**."))
    run = as_user.start(workshop.workflow(), f"Write {note}")
    run.finished()

    for kind in ("docx", "pptx", "pdf", "html"):
        made = as_user.post("/export/message", {"markdown": run.answer(), "format": kind, "filename": note})
        assert made["filename"] == f"{note}.{kind}"
        file = httpx.get(f"{BUILDER}{made['signed_url']}").raise_for_status().content  # as a browser: without a sign-in
        said = shown_in(file, kind)
        assert "Report" in said and note in said, f"The {kind} file does not hold the answer"


def test_a_document_of_a_knowledge_base_is_read_in(workshop):
    """The backend stores the file and the worker reads it. Without Neo4j, which this stack does not have."""
    said = tag()
    store = workshop.api.post("/rag", {
        "name": said, "mode": "vector", "config": {"embedding_model": f"openai/{workshop.model['name']}"},
    })
    workshop.api.http.post(
        f"/rag/{store['id']}/documents", files={"file": ("manual.docx", word(said), TYPES["docx"][1])},
    ).raise_for_status()
    workshop.api.post(f"/rag/{store['id']}/extract")

    def read_in() -> bool:
        now = workshop.api.get(f"/rag/{store['id']}/status")
        assert now["status"] != "error", now
        return now["status"] not in ("processing", "draft")

    wait_until(read_in, "the document is read in")
    found = sql(f"SELECT count(*) FROM rag_embeddings WHERE rag_store_id = '{store['id']}' AND chunk_text LIKE '%{said}%'")
    assert found == "1"
