"""What becomes of a file that is broken, empty, locked, too big or not what its name says."""

import io
import zipfile

import fitz
import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.features import pdf_store
from app.routes import pdf
from tests.test_documents_are_kept import files, start  # noqa: F401

PDF, DOCX = "application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MB = 1024 * 1024


@pytest.fixture
def client(start) -> TestClient:  # noqa: F811
    return start()


def send(client: TestClient, content: bytes, name: str = "a.pdf", kind: str = PDF, **form):
    return client.post("/pdf/upload", files={"file": (name, content, kind)}, data=form)


def pages(client: TestClient, response) -> list[str]:
    assert response.status_code == 200, response.text
    read = client.get(f"/pdf/{response.json()['document_id']}/pages", params={"count": 50}).json()
    return [page["text"] for page in read["pages"]]


def a_pdf(*texts: str, **save) -> bytes:
    document = fitz.open()
    for text in texts:
        document.new_page().insert_text((72, 72), text)
    return document.tobytes(**save)


def a_docx(*paragraphs: str, rows: list[list[str]] | None = None) -> bytes:
    document, out = Document(), io.BytesIO()
    for text in paragraphs:
        document.add_paragraph(text)
    if rows:
        table = document.add_table(len(rows), len(rows[0]))
        for row, texts in zip(table.rows, rows):
            for cell, text in zip(row.cells, texts):
                cell.text = text
    document.save(out)
    return out.getvalue()


# -- refused ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("content,name", [
    (b"", "a.pdf"), (b"", "a.docx"), (b"hello", "a.pdf"), (b"hello", "a.docx"),
    (a_pdf("Text"), "a.docx"), (a_docx("Text")[:200], "a.docx"),
    (a_pdf("Secret", encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw"), "locked.pdf"),
], ids=[
    "empty pdf", "empty docx", "text as pdf", "text as docx", "pdf named docx", "half a docx", "password",
])
def test_what_cannot_be_read_is_refused_and_not_kept(client, files, content, name):  # noqa: F811
    response = send(client, content, name)
    assert response.status_code == 422 and "Secret" not in response.text and files_or_none(files) == []


def files_or_none(files) -> list[str]:  # noqa: F811
    try:
        return files()
    except FileNotFoundError:  # nothing was ever kept
        return []


@pytest.mark.parametrize("name,kind", [("a.exe", "application/octet-stream"), ("pdf", ""), ("a.pdf.zip", "application/zip")])
def test_other_kinds_are_not_opened(client, name, kind):
    assert send(client, a_pdf("Text"), name, kind).status_code == 400


@pytest.mark.parametrize("over,status", [(-1, 200), (0, 200), (1, 413)])
def test_the_size_of_a_file(client, monkeypatch, over, status):
    content = a_pdf("Text")
    monkeypatch.setattr(pdf, "MAX_FILE_SIZE", len(content) - over)
    assert send(client, content).status_code == status


@pytest.mark.parametrize("over,status", [(-1, 200), (0, 200), (1, 413)])
def test_the_size_of_what_is_packed_in_a_file(client, monkeypatch, over, status):
    """A few hundred kilobytes can hold gigabytes."""
    content = a_docx("Text")
    unpacked = sum(entry.file_size for entry in zipfile.ZipFile(io.BytesIO(content)).infolist())
    monkeypatch.setattr(pdf_store, "MAX_UNPACKED", unpacked - over, raising=False)
    assert send(client, content, "a.docx", DOCX).status_code == status


def test_a_zip_bomb_is_not_unpacked(client, monkeypatch):
    content = io.BytesIO(a_docx("Text"))
    with zipfile.ZipFile(content, "a", zipfile.ZIP_DEFLATED) as packed, packed.open("word/big.xml", "w") as big:
        for _ in range(201):  # one more than is allowed
            big.write(bytes(MB))
    assert len(content.getvalue()) < MB

    def unpack(*_args):
        raise AssertionError("unpacked")

    monkeypatch.setattr(zipfile.ZipFile, "read", unpack)
    assert send(client, content.getvalue(), "a.docx", DOCX).status_code == 413


# -- read ------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["pymupdf", "", "something", "PADDLEOCR"])
def test_a_page_without_text_is_still_a_page(client, method):
    assert pages(client, send(client, a_pdf("One", "", "Three"), method=method)) == ["One", "", "Three"]


def test_a_docx_with_the_name_of_a_pdf_is_read(client):
    assert pages(client, send(client, a_docx("Text"), "a.docx.pdf")) == ["Text"]


def test_names_in_capitals_and_without_a_kind(client):
    assert pages(client, send(client, a_pdf("Text"), "A.PDF", "")) == ["Text"]
    assert pages(client, send(client, a_docx("Text"), "A.DOCX", "")) == ["Text"]


def test_nothing_of_a_docx_is_lost_between_its_pages(client):
    limit = pdf_store.DOCX_PAGE_CHAR_LIMIT
    texts = ["Ω" * limit, "a" * (limit - 1), "b", "c" * (3 * limit), "😀 end"]
    read = pages(client, send(client, a_docx(*texts, rows=[["Name", "Sum"], ["Ann", "7"]]), "a.docx", DOCX))
    assert "\n".join(read).split("\n") == [*texts, "Name | Sum", "Ann | 7"]
    assert len(read) == 4


def test_an_empty_docx_has_no_pages(client):
    assert pages(client, send(client, a_docx("", "   "), "a.docx", DOCX)) == []


@pytest.mark.parametrize("start_at,count,numbers,more", [
    (1, 2, [1, 2], True), (2, 1, [2], True), (3, 1, [3], False), (3, 50, [3], False), (4, 1, [], False), (10**12, 1, [], False),
])
def test_which_pages_are_given(client, start_at, count, numbers, more):
    document_id = send(client, a_pdf("a", "b", "c")).json()["document_id"]
    read = client.get(f"/pdf/{document_id}/pages", params={"start": start_at, "count": count}).json()
    assert ([page["page"] for page in read["pages"]], read["has_more"]) == (numbers, more)


@pytest.mark.parametrize("query", [{"start": 0}, {"start": -1}, {"count": 0}, {"count": 51}, {"start": "x"}])
def test_pages_that_cannot_be(client, query):
    document_id = send(client, a_pdf("a")).json()["document_id"]
    assert client.get(f"/pdf/{document_id}/pages", params=query).status_code == 422


def test_no_website_reads_what_the_service_has():
    """Only the backend asks it. A page that is open in somebody's browser gets no leave to read an answer."""
    from app.main import app

    answer = TestClient(app).get("/health", headers={"Origin": "https://other.example"})
    assert answer.status_code == 200 and "access-control-allow-origin" not in answer.headers
