"""An installation without a file storage says so, at once. A file that is missing in a real one is something else."""

import httpx
import pytest
from storage3 import SyncStorageClient
from storage3.exceptions import StorageApiError

from app.dal import storage_dal
from app.features.export import export_service
from app.features.shared_files import names
from app.features.tools import file_download_tool, sandbox_tool
from app.utils.errors import NoFileStorageError

SENTENCE = NoFileStorageError().message
# What deploy/db/gateway.conf answers to everything but the database.
PAGE = (
    "<html>\r\n<head><title>404 Not Found</title></head>\r\n<body>\r\n<center><h1>404 Not Found</h1></center>\r\n"
    "<hr><center>nginx/1.27.5</center>\r\n</body>\r\n</html>\r\n"
)
MISSING = {"statusCode": "404", "error": "not_found", "message": "Object not found"}


@pytest.fixture(autouse=True)
def storage(fake_db, monkeypatch, tmp_path):
    """The real client of the storage, and what answers it. ``asked`` are the calls."""
    class Storage:
        answer = httpx.Response(404, html=PAGE)
        asked: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        here.asked.append(request.url.path)
        return here.answer

    async def convert(*args, **kwargs):
        return b"document"

    here = Storage()
    here.asked = []
    fake_db.storage = SyncStorageClient(
        "http://gateway/storage/v1/", {}, http_client=httpx.Client(transport=httpx.MockTransport(handle)),
    )
    monkeypatch.setattr(storage_dal, "_UPLOAD_RETRY_DELAY", 0)
    monkeypatch.setattr(export_service, "convert_markdown", convert)
    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path))
    return here


SENDS = {
    "a message": ("/export/message", {"json": {"markdown": "Hello", "format": "html"}}),
    "a conversation": (
        "/export/conversation", {"json": {"messages": [{"role": "user", "content": "Hello"}], "format": "pdf"}},
    ),
    "an attachment": ("/attachments/upload", {"files": {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}}),
    "a template": ("/templates/upload", {
        "files": {"file": ("a.docx", b"x", "application/octet-stream")}, "data": {"name": "A", "category": "report"},
    }),
    "a document": ("/rag/s-1/documents", {"files": {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}}),
    "a new address": ("/attachments/refresh-url", {"json": {"storage_path": "people/ann/a.pdf"}}),
}


@pytest.mark.parametrize("what", SENDS)
async def test_the_person_reads_that_there_is_none(client, as_role, fake_db, storage, what):
    as_role("SuperAdmin", "ann")
    fake_db.seed("rag_stores", {"id": "s-1", "name": "Docs"})
    path, request = SENDS[what]
    response = await client.post(path, **request)
    assert (response.status_code, response.json()) == (503, {"detail": SENTENCE})
    assert len(storage.asked) == 1, "trying again cannot help"


async def test_a_file_that_a_real_storage_does_not_have_is_none_of_that(storage):
    storage.answer = httpx.Response(404, json=MISSING)
    with pytest.raises(StorageApiError):
        await storage_dal.download_file("a.pdf")
    storage.answer = httpx.Response(404)  # without a body
    with pytest.raises(StorageApiError):
        await storage_dal.download_file("a.pdf")
    storage.answer = httpx.Response(502, html=PAGE)
    with pytest.raises(StorageApiError):
        await storage_dal.upload_file(b"x", "a.pdf", "application/pdf")
    assert len(storage.asked) == 5, "an upload is tried three times"


async def test_the_agent_is_told_and_gets_no_link(tmp_path):
    (tmp_path / names.own_name("report.pdf")).write_bytes(b"report")
    tools = {tool.name: tool for tool in file_download_tool.create_file_download_tools()}
    said = await tools["get_pdf_download_link"].ainvoke({"filename": "report.pdf"})
    assert said.startswith(SENTENCE) and "http" not in said


async def test_so_is_the_one_that_exports_from_its_sandbox(monkeypatch):
    class Sandbox(sandbox_tool.SandboxSession):
        async def request(self, *args, **kwargs):
            return httpx.Response(200, json={"content_base64": "eA=="}, request=httpx.Request("GET", "http://sandbox"))

    tools, _ = sandbox_tool.create_sandbox_tools(Sandbox())
    said = await next(tool for tool in tools if tool.name == "sandbox_export_file").ainvoke({"path": "a.txt"})
    assert said.startswith(SENTENCE) and "http" not in said
