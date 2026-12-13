"""The API and the worker find the documents-reader at one address, read in one place."""

import pathlib

import pytest
import yaml

from app.features.channels import file_processor, ocr_extractor
from app.features.tools import document_reader_tool
from app.graph.nodes import document_ingestion_node
from app.utils import config

COMPOSE = pathlib.Path(__file__).parents[4] / "docker-compose.yml"


@pytest.mark.parametrize("use,asked", [
    (lambda: file_processor._process_pdf(b"x", "a.pdf"), "POST /pdf/upload"),
    (lambda: file_processor._process_document(b"x", "a.docx"), "POST /pdf/upload"),
    (lambda: ocr_extractor._ocr_via_documents_reader(b"x", "a.png"), "POST /ocr/image"),
    (lambda: document_reader_tool.create_read_document_pages_tool().ainvoke({"document_id": "d"}), "GET /pdf/d/pages"),
    (lambda: document_reader_tool.create_get_document_info_tool().ainvoke({"document_id": "d"}), "GET /pdf/d/metadata"),
    (lambda: document_reader_tool.delete_document("d"), "DELETE /pdf/d"),
    (lambda: document_ingestion_node._get_attachment_bytes({"document_id": "d"}), "GET /pdf/d/download"),
])
async def test_everyone_asks_the_same_reader(reader, monkeypatch, tmp_path, use, asked):
    monkeypatch.setattr(file_processor, "SHARED_VOLUME_DIR", str(tmp_path))
    reader.documents["d"] = "text"
    await use()
    assert reader.asked == [asked]


def test_without_a_setting_it_is_the_service_of_compose(monkeypatch):
    monkeypatch.delenv("DOCUMENTS_READER_URL", raising=False)
    assert config.get_documents_reader_url() == "http://documents-reader:8030"


@pytest.mark.skipif(not COMPOSE.exists(), reason="the container has only the backend")
def test_compose_gives_the_worker_the_same_address_as_the_backend():
    services = yaml.safe_load(COMPOSE.read_text())["services"]
    backend, worker = (
        services[name]["environment"].get("DOCUMENTS_READER_URL")
        for name in ("workflow-builder-backend", "workflow-worker")
    )
    assert backend and worker == backend


@pytest.mark.skipif(not COMPOSE.exists(), reason="the container has only the backend")
def test_compose_keeps_the_files_of_the_reader_in_a_volume_of_its_own():
    compose = yaml.safe_load(COMPOSE.read_text())
    users = {
        (name, mount) for name, service in compose["services"].items()
        for mount in service.get("volumes", []) if str(mount).startswith("documents-reader-data:")
    }
    assert users == {("documents-reader", "documents-reader-data:/app/data/documents")}
    assert "documents-reader-data" in compose["volumes"]
