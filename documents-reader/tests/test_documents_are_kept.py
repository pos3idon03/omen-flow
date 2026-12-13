"""An approval may come days after a file was sent, so the file must still be readable then."""

import importlib
import json
import os
import time

import fitz
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.features import pdf_store
from app.routes import pdf

DAY = 24 * 3600


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Start the service anew, as a restart does. Returns its client."""
    monkeypatch.setenv("DOCUMENTS_DIR", str(tmp_path / "documents"))

    def restart() -> TestClient:
        importlib.reload(pdf_store)
        importlib.reload(pdf)
        app = FastAPI()
        app.include_router(pdf.router, prefix="/pdf")
        return TestClient(app)

    yield restart
    monkeypatch.undo()
    restart()


@pytest.fixture
def files(tmp_path):
    """The names of what is on the disk."""
    return lambda: sorted(p.name for p in (tmp_path / "documents").iterdir())


def upload(client: TestClient, name: str = "a.pdf", text: str = "Invoice 7") -> str:
    document = fitz.open()
    for number in (1, 2):
        document.new_page().insert_text((72, 72), f"{text} page {number}")
    response = client.post("/pdf/upload", files={"file": (name, document.tobytes(), "application/pdf")})
    assert response.status_code == 200, response.text
    return response.json()["document_id"]


def age(tmp_path, document_id: str, days: float) -> None:
    then = time.time() - days * DAY
    os.utime(tmp_path / "documents" / f"{document_id}.json", (then, then))


def test_a_file_is_readable_after_a_restart(start):
    document_id = upload(start())
    client = start()
    page = client.get(f"/pdf/{document_id}/pages", params={"start": 2, "count": 1}).json()
    assert page == {"pages": [{"page": 2, "text": "Invoice 7 page 2"}], "has_more": False, "total_pages": 2}
    meta = client.get(f"/pdf/{document_id}/metadata").json()
    assert (meta["filename"], meta["total_pages"]) == ("a.pdf", 2)
    assert abs(meta["created_at"] - time.time()) < 60


def test_a_file_is_kept_for_seven_days(start, tmp_path):
    client = start()
    recent, old = upload(client), upload(client)
    age(tmp_path, recent, 6.9)
    age(tmp_path, old, 7.1)
    client = start()
    assert pdf_store._purge_expired() == 1
    assert client.get(f"/pdf/{recent}/pages").status_code == 200
    assert client.get(f"/pdf/{old}/pages").status_code == 404


def test_a_file_is_deleted_at_the_end_of_its_run(start, files):
    client = start()
    document_id, other = upload(client), upload(client)
    client = start()
    assert client.delete(f"/pdf/{document_id}").status_code == 204
    assert client.delete(f"/pdf/{document_id}").status_code == 404
    assert client.get(f"/pdf/{document_id}/pages").status_code == 404
    assert files() == [f"{other}.json"]


@pytest.mark.parametrize("name", ["../../evil.pdf", "/etc/evil.pdf", "ά β.pdf"])
def test_the_name_of_a_file_is_no_name_on_the_disk(start, files, name):
    client = start()
    document_id = upload(client, name)
    assert files() == [f"{document_id}.json"]
    assert client.get(f"/pdf/{document_id}/metadata").json()["filename"] == name


@pytest.mark.parametrize("document_id", ["..%2Fsecret", "%2E%2E%2Fsecret", "..", "secret", "A" * 32, "0" * 32 + "%0A"])
def test_only_an_id_of_the_service_is_looked_up(start, tmp_path, document_id):
    client = start()
    upload(client)
    page = json.dumps({"filename": "s", "pages": ["hidden"], "method": "pymupdf", "created_at": 1.0})
    for place in (tmp_path / "secret.json", tmp_path / "documents" / "secret.json"):
        place.write_text(page)
    for use in (pdf_store.get_pages, pdf_store.get_metadata):
        assert use(document_id.replace("%2F", "/").replace("%2E", ".").replace("%0A", "\n")) is None
    assert not pdf_store.delete_document(document_id.replace("%2F", "/").replace("%2E", ".").replace("%0A", "\n"))
    assert "hidden" not in client.get(f"/pdf/{document_id}/pages").text
    assert (tmp_path / "secret.json").exists()


def test_a_file_that_was_not_written_whole_is_not_left(start, files, monkeypatch):
    client = start()
    document_id = upload(client)

    def full(*args):
        raise OSError(28, "No space left on device", "/private/place")

    monkeypatch.setattr(pdf_store.os, "replace", full)
    response = client.post("/pdf/upload", files={"file": ("b.pdf", _one_page(), "application/pdf")})
    assert response.status_code == 507 and "/private" not in response.text
    assert files() == [f"{document_id}.json"]


def _one_page() -> bytes:
    document = fitz.open()
    document.new_page()
    return document.tobytes()


def test_the_cleanup_goes_on_after_an_error(start, monkeypatch):
    start()
    rounds = []

    class Stop(BaseException):
        pass

    async def sleep(seconds):
        rounds.append(seconds)
        if len(rounds) == 3:
            raise Stop

    def broken():
        raise OSError("disk")

    monkeypatch.setattr(pdf_store.asyncio, "sleep", sleep)
    monkeypatch.setattr(pdf_store, "_purge_expired", broken)
    with pytest.raises(Stop):
        pdf_store._cleanup_loop().send(None)
    assert len(rounds) == 3
