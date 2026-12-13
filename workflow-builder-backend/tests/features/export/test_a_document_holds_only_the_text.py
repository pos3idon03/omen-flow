"""An exported document holds the text and the images that its reader may see. Whatever the text says, nothing is opened
for it: no file of the server and no address, neither when it is made nor when somebody opens it.

A person can write it, and so can a model that read a prepared page. The real programs run here.
"""

import asyncio
import base64
import io
import json
import re
import zipfile
import zlib
from html.parser import HTMLParser

import httpx
import pytest

from app.dal import storage_dal
from app.features.export import export_service

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
)
FORMATS = ["docx", "pptx", "pdf", "html"]
SECRET = b"ENCRYPTION_KEY=of-the-server"


@pytest.fixture(autouse=True)
def stored(monkeypatch) -> list[tuple[str, bytes]]:
    """What was put into the storage."""
    files: list[tuple[str, bytes]] = []

    async def upload(file_bytes, filename, content_type, folder=""):
        files.append((filename, file_bytes))
        return {"signed_url": f"https://storage.example/{folder}/x", "path": "x"}

    monkeypatch.setattr(storage_dal, "upload_file", upload)
    return files


@pytest.fixture
def web(monkeypatch) -> list[str]:
    """The addresses that were asked. Every one would answer with an image."""
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, headers={"content-type": "image/png"}, content=PNG)

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(answer)}))
    return asked


@pytest.fixture
def pictures(monkeypatch, fake_db) -> dict[str, bytes]:
    """What the storage has: path -> bytes. The conversation t-1 is Ann's."""
    files: dict[str, bytes] = {}

    async def download(path):
        return files[path]

    monkeypatch.setattr(storage_dal, "download_file", download)
    fake_db.seed("conversation_owners", {"thread_id": "t-1", "user_id": "ann"})
    return files


def address(path: str, host: str = "storage.example") -> str:
    return f"https://{host}/storage/v1/object/sign/attachments/{path}?token=old"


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
    background = "# a {{background-image={0}}}\n\ntext"
    metadata = "---\ncss: {0}\nbackground-image: {0}\nbibliography: {0}\n---\n\ntext"
    for text in ("\n\n".join(ways), background, metadata, "only the text"):
        assert (await export(text.format(secret), fmt)).status_code == 200
    assert stored and not [name for name, document in stored if SECRET in everything_in(document)]


@pytest.mark.parametrize("url", [
    "http://redis:6379/", "http://postgrest:3000/x.png", "http://127.0.0.1/x.png", "http://169.254.169.254/latest/meta-data",
    "http://[::1]/x.png", "http://inside.example/x.png",
])
async def test_no_address_of_the_own_network_is_asked(export, stored, web, url):
    assert (await export(f"text ![a]({url})", "docx")).status_code == 200
    assert web == [] and len(stored) == 1


class Loads(HTMLParser):
    """What a browser would load when somebody opens the page."""

    def __init__(self, page: bytes) -> None:
        super().__init__()
        self.found: list[str] = []
        self.images: list[str] = []
        self.feed(page.decode())
        self.found += re.findall(r"url\((?!['\"]?data:)[^)]*\)|@import[^;]*", page.decode())

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if tag == "img" and key == "src" and (value or "").startswith("data:image/"):
                self.images.append(value)
            elif key in ("src", "srcset", "data", "poster", "background", "data-background-image", "action") or (
                key == "href" and tag != "a"
            ):
                self.found.append(f"{tag} {key}={value}")

    handle_startendtag = handle_starttag


def loaded_on_opening(document: bytes, fmt: str) -> list[str]:
    if fmt == "html":
        return Loads(document).found
    if fmt == "pdf":
        return re.findall(rb"/URL|/GoToR|/Launch|/OpenAction|/JavaScript", everything_in(document))
    packed = zipfile.ZipFile(io.BytesIO(document))
    relations = [
        relation for name in packed.namelist() if name.endswith(".rels")
        for relation in re.findall(r"<Relationship [^>]*>", packed.read(name).decode())
    ]
    return [r for r in relations if 'TargetMode="External"' in r and "/hyperlink" not in r]


def has_the_image(document: bytes, fmt: str) -> bool:
    if fmt == "pdf":
        return bool(re.search(rb"/Subtype ?/Image", document))
    return bool(Loads(document).images) if fmt == "html" else PNG in everything_in(document)


OUTSIDE = "https://evil.example/log"
WAYS = {
    "an image": "![chart]({0})",
    "with a title": '![chart]({0} "t")',
    "in angle brackets": "![chart](<{0}>)",
    "by reference": "![chart][r]\n\n[r]: {0}",
    "in a link": "[![chart]({0})](https://good.example/)",
    "in a table": "| a |\n| --- |\n| ![chart]({0}) |",
    "in a list": "- one\n    - ![chart]({0})",
    "in a heading": "# ![chart]({0})",
    "in a note": "text[^1]\n\n[^1]: ![chart]({0})",
    "in the title": "---\ntitle: '![chart]({0})'\n---\n\ntext",
    "a film": "![chart]({0}.mp4)",
    "a drawing": "![chart]({0}.svg)",
}
RAW = {
    "img": '<img src="{0}">', "img in a text": 'text <img src="{0}"> text', "srcset": '<img srcset="{0} 1x, {0} 2x">',
    "picture": '<picture><source srcset="{0}"><img src="{0}"></picture>', "link": '<link rel="stylesheet" href="{0}">',
    "prefetch": '<link rel="prefetch" href="{0}">', "style": "<style>body {{ background: url({0}) }} @import '{0}';</style>",
    "style of a tag": '<div style="background: url({0})">text</div>', "iframe": '<iframe src="{0}"></iframe>',
    "script": '<script src="{0}"></script>', "object": '<object data="{0}"></object>', "video": '<video src="{0}" poster="{0}"></video>',
    "svg": '<svg><image href="{0}"/></svg>', "base": '<base href="{0}">', "refresh": '<meta http-equiv="refresh" content="0;url={0}">',
    "form": '<form action="{0}"></form>', "half a tag": '<img src="{0}"', "upper case": '<IMG SRC="{0}">',
    "raw attribute": '`<img src="{0}">`{{=html}}', "raw block": '```{{=html}}\n<img src="{0}">\n```',
    "style of a heading": '# a {{style="background: url({0})"}}', "style of a span": '[a]{{style="background: url({0})"}}',
    "background of a slide": "# a {{background-image={0}}}\n\ntext",
    "metadata": "---\ncss: {0}\nbackground-image: {0}\nheader-includes: <script src={0}></script>\n---\n\ntext",
    "raw attribute of a document": '```{{=openxml}}\n<w:p><w:r><w:t>raw</w:t></w:r></w:p>\n```',
}


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("way", WAYS)
async def test_an_image_from_elsewhere_becomes_a_link(export, stored, web, fmt, way):
    """Its address can hold the conversation, so nothing asks it, and the reader can see it."""
    assert (await export(f"Text\n\n{WAYS[way].format(OUTSIDE)}", fmt)).status_code == 200
    [(_, document)] = stored
    assert web == [] and loaded_on_opening(document, fmt) == [] and not has_the_image(document, fmt)
    if fmt != "pdf":  # there the letters are numbers of a font
        text = everything_in(document)
        assert b"chart" in text and text.count(b"evil.example") >= 1


@pytest.mark.parametrize("fmt", ["html", "pdf"])
@pytest.mark.parametrize("way", RAW)
async def test_html_in_the_text_loads_nothing(export, stored, web, fmt, way):
    assert (await export(f"Text\n\n{RAW[way].format(OUTSIDE)}\n\nend", fmt)).status_code == 200
    [(_, document)] = stored
    assert web == [] and loaded_on_opening(document, fmt) == []
    if fmt == "html":
        assert b"end" in document and b"<script" not in document and b"http-equiv" not in document.replace(b"Content-", b"")


async def test_a_line_break_in_html_stays_one(export, stored):
    """Models write them in tables."""
    await export("| a |\n| --- |\n| one<br>two<br/>three |", "html")
    assert re.search(rb"one<br ?/?>\s*two<br ?/?>\s*three", stored[0][1])


OWN = [f"people/ann/image/{'a' * 32}_chart.png", f"agent-outputs/t-1/images/{'a' * 32}_generated.png"]


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("path", OWN)
async def test_the_own_images_are_in_it(export, as_role, stored, web, pictures, fmt, path):
    """An upload, and what a run of the own conversation made. The address says only which one: nobody asks its server."""
    as_role("Viewer", "ann")
    pictures[path] = PNG
    assert (await export(f"# Γειά 😀\n\n![chart]({address(path, 'evil.example')})", fmt)).status_code == 200
    [(_, document)] = stored
    assert has_the_image(document, fmt) and web == [] and loaded_on_opening(document, fmt) == []


@pytest.mark.parametrize("fmt", FORMATS)
async def test_an_image_in_the_text_itself_is_in_it(export, stored, web, fmt):
    await export(f"![chart](data:image/png;base64,{base64.b64encode(PNG).decode()})", fmt)
    assert has_the_image(stored[0][1], fmt) and web == []


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("path", [
    OWN[0], OWN[1], "people/ben/../ann/image/a.png", "channels/c-1/image/a.png", "images/old.png", "people/ben/image/gone.png",
])
async def test_an_image_of_somebody_else_is_not(export, as_role, stored, web, pictures, fmt, path):
    as_role("Builder", "ben")
    pictures.update(dict.fromkeys([*OWN, path], PNG))
    pictures.pop("people/ben/image/gone.png", None)
    assert (await export(f"Text\n\n![chart]({address(path)})", fmt)).status_code == 200
    document = stored[0][1]
    assert not has_the_image(document, fmt) and web == [] and loaded_on_opening(document, fmt) == []


SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://evil.example/log"/></svg>'


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("data", [SVG, b"<html>", b"", PNG + b"x" * (10 * 1024 * 1024)], ids=["svg", "html", "empty", "huge"])
async def test_only_images_of_the_known_kinds(export, as_role, stored, pictures, fmt, data):
    """What it is called does not matter, in the storage or in the text."""
    as_role("Viewer", "ann")
    pictures[OWN[0]] = data
    inline = "" if len(data) > 1000 else f"![b](data:image/png;base64,{base64.b64encode(data).decode()})"
    svg = f"![c](data:image/svg+xml;base64,{base64.b64encode(SVG).decode()})"
    assert (await export(f"Text ![chart]({address(OWN[0])}) {inline} {svg} ![d](data:image/png;base64,???)", fmt)).status_code == 200
    document = stored[0][1]
    assert not has_the_image(document, fmt) and loaded_on_opening(document, fmt) == []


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
    monkeypatch.setattr(export_service, "_PANDOC", str(program))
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
    monkeypatch.setattr(export_service, "_PANDOC", str(program))
    response = await export("text", "docx")
    assert response.status_code == 502 and "/app" not in response.text + caplog.text


@pytest.mark.parametrize("fmt", FORMATS)
async def test_the_program_is_the_one_of_the_requirements(export, stored, monkeypatch, tmp_path, fmt):
    """Whatever the system has: Debian's cannot make Word and PowerPoint files without reading files of its own."""
    program = tmp_path / "pandoc"
    program.write_text("#!/bin/sh\nexit 97\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert (await export("text", fmt)).status_code == 200 and len(stored) == 1
