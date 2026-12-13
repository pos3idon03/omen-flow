"""An exported document holds the text and its images. Whatever the text says, it opens no file of the server and no address.

A person can write it, and so can a model that read a prepared page. The real programs run here.
"""

import asyncio
import base64
import io
import json
import re
import zipfile
import zlib
from pathlib import Path

import httpx
import pypandoc
import pytest

from app.dal import storage_dal
from app.features.export import export_service
from app.utils import url_validator

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
)
FORMATS = ["docx", "pptx", "pdf", "html"]
SECRET = b"ENCRYPTION_KEY=of-the-server"


@pytest.fixture(autouse=True)
def stored(monkeypatch) -> list[tuple[str, bytes]]:
    """What was put into the storage. ``pandoc`` is found as in the image of the backend."""
    files: list[tuple[str, bytes]] = []

    async def upload(file_bytes, filename, content_type, folder=""):
        files.append((filename, file_bytes))
        return {"signed_url": f"https://storage.example/{folder}/x", "path": "x"}

    monkeypatch.setattr(storage_dal, "upload_file", upload)
    monkeypatch.setenv("PATH", str(Path(pypandoc.get_pandoc_path()).parent), prepend=":")
    return files


@pytest.fixture
def web(monkeypatch) -> list[str]:
    """The addresses that were asked. Every one answers with an image, or as its path says."""
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        path = request.url.path
        if path == "/moved":
            return httpx.Response(302, headers={"location": "http://redis:6379/"})
        if path == "/page":
            return httpx.Response(200, headers={"content-type": "text/html"}, content=SECRET)
        if path == "/huge":
            return httpx.Response(200, headers={"content-type": "image/png"}, content=b"x" * (export_service._MAX_IMAGE_SIZE + 1))
        if path == "/down":
            raise httpx.ConnectTimeout("slow", request=request)
        return httpx.Response(200, headers={"content-type": "image/png"}, content=PNG)

    real = httpx.AsyncClient
    monkeypatch.setattr(
        export_service.httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(answer)}),
    )
    return asked


@pytest.fixture
def export(client):
    async def send(markdown: str, fmt: str, filename: str | None = None) -> httpx.Response:
        body = json.dumps({"markdown": markdown, "format": fmt, "filename": filename})
        return await client.post("/export/message", content=body, headers={"content-type": "application/json"})

    return send


def everything_in(document: bytes) -> bytes:
    """The document with whatever is packed in it unpacked."""
    found = [document]
    if document.startswith(b"PK"):
        packed = zipfile.ZipFile(io.BytesIO(document))
        found += [packed.read(name) for name in packed.namelist()]
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", document, re.S):
        try:
            found.append(zlib.decompress(stream))
        except zlib.error:
            pass
    return b"\n".join(found)


@pytest.mark.parametrize("fmt", FORMATS)
async def test_no_way_to_write_it_opens_a_file_of_the_server(export, tmp_path, stored, fmt):
    secret = tmp_path / "secret.env"
    secret.write_bytes(SECRET)
    (tmp_path / "secret.png").write_bytes(SECRET)
    ways = [
        "![a]({0})", "![a](file://{0})", "![a]({0}.png)", "![a][r]\n\n[r]: {0}", "[a](file://{0}){{rel=attachment}}",
        '<a rel="attachment" href="file://{0}">a</a>', '<link rel="attachment" href="file://{0}">',
        '<img src="file://{0}">', '<object data="file://{0}"></object>', '<link rel="stylesheet" href="file://{0}">',
        "```{{include={0}}}\n```",
    ]
    # A presentation that cannot have its images is not made at all.
    background = "# a {{background-image={0}}}\n\ntext"
    metadata = "---\ncss: {0}\nbackground-image: {0}\nbibliography: {0}\n---\n\ntext"
    for text in ("\n\n".join(ways), background, metadata, "only the text"):
        assert (await export(text.format(secret), fmt)).status_code in (200, 502 if fmt == "pptx" else 200)
    assert stored and not [name for name, document in stored if SECRET in everything_in(document)]


@pytest.mark.parametrize("fmt", ["docx", "pptx", "pdf"])
async def test_the_images_of_the_text_are_in_it(export, stored, web, fmt):
    response = await export("# Γειά 😀\n\n![chart](https://storage.example/a.png?token=1)", fmt)
    assert response.status_code == 200 and web == ["https://storage.example/a.png?token=1"]
    [(_, document)] = stored
    if fmt == "pdf":
        assert b"/Subtype /Image" in document or b"/Subtype/Image" in document
    else:
        assert PNG in everything_in(document)


@pytest.mark.parametrize("url", [
    "http://redis:6379/", "http://postgrest:3000/x.png", "http://127.0.0.1/x.png", "http://169.254.169.254/latest/meta-data",
    "http://[::1]/x.png", "http://inside.example/x.png",
])
async def test_no_address_of_the_own_network_is_asked(export, monkeypatch, stored, web, url):
    monkeypatch.setattr(url_validator, "_resolve_host", lambda host: ["10.0.0.5"] if host == "inside.example" else [])
    assert (await export(f"text ![a]({url})", "docx")).status_code == 200
    assert web == [] and len(stored) == 1


@pytest.mark.parametrize("fmt", ["docx", "pptx"])
@pytest.mark.parametrize("path", ["moved", "page", "huge", "down"])
async def test_an_image_that_cannot_be_had_leaves_the_text_and_a_link(export, stored, web, path, fmt):
    assert (await export(f"Text\n\n![chart](https://storage.example/{path})", fmt)).status_code == 200
    assert web == [f"https://storage.example/{path}"]
    document = everything_in(stored[0][1])
    assert b"Text" in document and b"chart" in document and f"https://storage.example/{path}".encode() in document
    assert SECRET not in document


@pytest.mark.parametrize("markdown,status", [("", 422), (" \n\t", 400), ("\0", 200), ("x" * 200_000, 200), ("\ud800", 422)])
async def test_empty_long_and_odd_texts(export, markdown, status):
    assert (await export(markdown, "docx")).status_code == status


@pytest.mark.parametrize("name,expected", [
    ("Αναφορά", "Αναφορά.docx"), ("report.docx", "report.docx"), ("report.DOCX", "report.DOCX"), ("Ω" * 300, "Ω" * 300 + ".docx"),
    ("../../etc/passwd", None), ("a\\b", None), ("a/b", None), ("", None), ("  ", None), (None, None),
    ('a"; filename="b', None), ("a\r\nX-Header: b", None), ("-o", "-o.docx"),
])
async def test_the_name_of_the_file(export, stored, name, expected):
    response = await export("text", "docx", name)
    assert response.status_code == 200
    [(stored_name, _)] = stored
    assert response.json()["filename"] == stored_name
    assert stored_name == expected if expected else re.fullmatch(r"export_[0-9a-f]{8}\.docx", stored_name)


async def test_a_program_that_never_ends_is_ended(export, monkeypatch, tmp_path):
    program = tmp_path / "pandoc"
    program.write_text("#!/bin/sh\nexec sleep 30\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    monkeypatch.setattr(export_service, "_PANDOC_TIMEOUT", 0.05)
    running = []
    start = asyncio.create_subprocess_exec

    async def watched(*args, **kwargs):
        running.append(await start(*args, **kwargs))
        return running[-1]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", watched)
    response = await export("text", "docx")
    assert response.status_code == 502 and running[0].returncode == -9


async def test_what_the_program_says_stays_here(export, monkeypatch, tmp_path, caplog):
    program = tmp_path / "pandoc"
    program.write_text("#!/bin/sh\necho 'cannot read /app/data/secret' >&2\nexit 3\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    response = await export("text", "docx")
    assert response.status_code == 502 and "/app" not in response.text + caplog.text
