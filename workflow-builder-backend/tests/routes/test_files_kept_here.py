"""With the local database the backend keeps files itself. A link is the right to read one file for an hour, and nothing in it runs."""

import logging
import os
import time
from urllib.parse import quote, unquote

import httpx
import jwt
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from storage3 import SyncStorageClient

from app.dal import local_files, storage_dal
from app.features.export import export_service
from app.features.queue.tasks import rag_extraction_task
from app.features.shared_files import names, whose
from app.features.tools import file_download_tool
from app.graph.nodes import crew_agent, evaluator_node, final_response_node, plan_execute_agent, sequential_evaluator_node
from app.graph.nodes.agent_node import solo_loop, validation
from app.utils import image_upload
from app.utils.errors import FileNotStoredError
from app.utils.llm_compat import VendorAdapter
from app.utils.log_masking import MaskWebhookPathFilter, mask_path
from app.utils.url_preservation import expand_url_placeholders, extract_signed_urls_from_messages, replace_signed_urls_with_placeholders, restore_signed_urls
from tests.features.approvals.agent_kit import ScriptedModel

SECRET = "s" * 32
ROUTE = "/storage/v1/object/sign/attachments/"
PAGE = b"<script>alert(localStorage.token)</script>"
PATH = f"people/ann/{'0f' * 16}_page.html"


@pytest.fixture(autouse=True)
def folder(fake_db, monkeypatch, tmp_path):
    """The folder of the files. The database of the tests has no storage, so whatever asks it for one fails."""
    async def convert(*args, **kwargs):
        return b"document"

    monkeypatch.setenv("SUPABASE_URL", "http://supabase-gateway:8000")
    monkeypatch.setenv("FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path / "shared"))
    monkeypatch.setenv("WEBHOOK_BASE_URL", "https://omen.example/api/")
    monkeypatch.setenv("JWT_SECRET", SECRET)
    monkeypatch.setattr(export_service, "convert_markdown", convert)
    return tmp_path / "files"


@pytest.fixture
async def page(folder) -> str:
    """A stored web page, and the address of it at the backend."""
    await local_files.write(PATH, PAGE)
    return storage_dal.for_browser(await storage_dal.get_signed_url(PATH)).removeprefix("/api")


# -- the folder ---------------------------------------------------------------------------------------------------------------------------

async def test_a_file_comes_back_as_it_was(folder):
    stored = await storage_dal.upload_file(PAGE, "page.html", "text/html", folder="people/ann")
    path = stored["path"]
    assert (folder / path).read_bytes() == PAGE == await storage_dal.download_file(path)
    for _ in range(2):  # as with Supabase, it is no error when the file is gone
        await storage_dal.delete_file(path)
    assert os.listdir(folder / "people/ann") == []
    with pytest.raises(FileNotFoundError):
        await storage_dal.download_file(path)


async def test_nobody_sees_half_a_file(folder, monkeypatch):
    await local_files.write("a/b.txt", b"old")
    seen = []

    def cut_off(temporary, final):
        seen.append((os.path.exists(temporary), (folder / "a/b.txt").read_bytes()))
        raise OSError("the disk is full")

    monkeypatch.setattr(local_files.os, "replace", cut_off)
    with pytest.raises(OSError):
        await local_files.write("a/b.txt", b"new")
    assert seen == [(True, b"old")]
    assert os.listdir(folder / "a") == ["b.txt"]


@pytest.mark.parametrize("path", ["../secret.txt", "a/../../secret.txt", "{outside}/secret.txt", "link/secret.txt", "a\0b", "", ".", "\ud800"])
async def test_nothing_outside_the_folder_is_touched(folder, tmp_path, path):
    (tmp_path / "secret.txt").write_bytes(b"secret")
    folder.mkdir()
    (folder / "link").symlink_to(tmp_path)
    path = path.format(outside=tmp_path)
    for attempt in (local_files.write(path, b"x"), local_files.read(path), local_files.find(path), local_files.delete(path)):
        with pytest.raises(ValueError):
            await attempt
    assert (tmp_path / "secret.txt").read_bytes() == b"secret"
    assert sorted(os.listdir(tmp_path)) == ["files", "secret.txt"] and os.listdir(folder) == ["link"]


def almost_full(monkeypatch):
    monkeypatch.setattr(local_files, "_KEEP_FREE", 1 << 62)


def not_writable(monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(local_files.tempfile, "mkstemp", refuse)


def picture(text: str = "", count: int = 1) -> AIMessage:
    """What a model gives that makes pictures."""
    images = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,eA=="}}] * count
    return AIMessage(content=text, additional_kwargs={"images": images})


def no_link(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "")


def breaks(monkeypatch):
    async def upload(*args, **kwargs):
        raise ConnectionError("secret detail")
    monkeypatch.setattr(storage_dal, "upload_file", upload)


@pytest.mark.parametrize("fault,why", [(almost_full, FileNotStoredError().message), (no_link, ""), (breaks, "")])
async def test_a_picture_that_could_not_be_stored_is_told_and_not_paid_for_again(monkeypatch, fault, why):
    fault(monkeypatch)
    model = ScriptedModel(script=[picture("Here it is.")], seen=[])  # it fails when it is asked twice
    messages, status, _ = await solo_loop.run_solo(
        messages=[HumanMessage(content="Draw a cat")], llm_with_tools=model, llm_followup=model, tool_map={},
        node_name="painter", guard_configs={}, is_image_model=True, adapter=VendorAdapter(),
    )
    said = messages[-1].content
    assert (status, len(model.seen)) == ("success", 1)
    assert said == f"Here it is.\n\n{image_upload.NOT_STORED} {why}".strip() and "images" not in messages[-1].additional_kwargs
    for passes in (validation._is_image_generation_output, evaluator_node._is_image_generation_output, sequential_evaluator_node._is_image_output):
        assert passes(said), "a check that rejects it has it made again"


def draws(*script) -> ScriptedModel:
    return ScriptedModel(script=list(script), seen=[])


async def test_who_sums_up_cannot_leave_out_that_a_picture_was_not_stored(monkeypatch):
    lost = f"{image_upload.NOT_STORED} The disk is full."
    said = {"messages": [], "system_prompt": "", "llm": draws("All done.", "All done."), "adapter": VendorAdapter(), "tool_names": []}
    plan = await plan_execute_agent._synthesize(**said, step_results=["Step 1: a text", f"Step 2: {lost}\n\nMore"])
    crew = await crew_agent._synthesize_crew(**said, member_results=[f"[painter] {lost}"])
    assert plan[-1].content == crew[-1].content == f"All done.\n\n{lost}"

    async def writer(*args):
        return draws("All done.")

    monkeypatch.setattr(final_response_node, "_build_llm", writer)
    node = await final_response_node.create_final_response_node({})
    agents = [AIMessage(content=text, additional_kwargs={"agent": who}) for who, text in (("painter", lost), ("author", "A text."))]
    answer = (await node({"messages": [HumanMessage(content="Draw and write"), *agents]}))["messages"][-1].content
    assert answer == f"All done.\n\n{lost}"
    assert image_upload.keep_notice(answer, [lost]) == answer and image_upload.keep_notice("Fine.", ["A text."]) == "Fine."


@pytest.mark.parametrize("sent", ["data:image/png;base64,e", "https://127.0.0.1/a.png"])
async def test_a_picture_that_the_provider_sent_and_nobody_can_read_is_told_too(sent):
    message = AIMessage(content="", additional_kwargs={"images": [{"image_url": {"url": sent}}]})
    assert (await image_upload.extract_and_upload_images(message)).content == image_upload.NOT_STORED


async def test_so_is_one_that_is_only_linked_in_the_text(monkeypatch):
    async def fetched(url, label):
        return await image_upload._do_upload(b"x", "image/png", label)

    monkeypatch.setattr(image_upload, "_upload_from_http", fetched)
    almost_full(monkeypatch)
    text = "![cat](https://dalleprodsec.blob.core.windows.net/a.png)"
    said = (await image_upload.extract_and_upload_images(AIMessage(content=text))).content
    assert said == f"{text}\n\n{image_upload.NOT_STORED} {FileNotStoredError().message}"


async def test_a_picture_that_was_stored_stays_when_the_next_is_not(monkeypatch):
    real, left = storage_dal.upload_file, [1]

    async def upload(*args, **kwargs):
        if not left:
            raise FileNotStoredError
        left.pop()
        return await real(*args, **kwargs)

    monkeypatch.setattr(storage_dal, "upload_file", upload)
    said = (await image_upload.extract_and_upload_images(picture(count=3))).content
    assert said.count("![Generated Image](") == 1 and said.count(image_upload.NOT_STORED) == 1


async def test_a_model_that_made_no_picture_is_still_asked_again():
    model = ScriptedModel(script=["I drew a cat.", picture()], seen=[])
    messages, status, _ = await solo_loop.run_solo(
        messages=[HumanMessage(content="Draw a cat")], llm_with_tools=model, llm_followup=model, tool_map={},
        node_name="painter", guard_configs={}, is_image_model=True, adapter=VendorAdapter(),
    )
    assert (status, len(model.seen)) == ("success", 2) and "![Generated Image](" in messages[-1].content


@pytest.mark.parametrize("original,shown", [
    ("Αναφορά 2026.pdf", "Αναφορά_2026.pdf"), ("Αναφορά.pdf", "Αναφορά.pdf"),  # the second as a Mac writes it
    ('a";\r\nb).pdf', "a_b.pdf"), ("a.p]f", "a.p_f"),
])
async def test_a_file_keeps_its_name_in_any_alphabet(client, original, shown):
    stored = await storage_dal.upload_file(b"x", original, "application/pdf", folder="people/ann")
    assert stored["path"].partition("_")[2] == shown
    response = await client.get(storage_dal.for_browser(stored["signed_url"]).removeprefix("/api"))
    assert quote(shown, safe="") in response.headers["content-disposition"] and response.content == b"x"


async def test_an_upload_stays_that_of_its_owner_in_any_alphabet(client, as_role):
    as_role("Builder", "ann")
    sent = {"file": ("Αναφορά.pdf", b"%PDF-1.4", "application/pdf")}
    path = (await client.post("/attachments/upload", files=sent)).json()["attachment"]["storage_path"]
    assert path.endswith("_Αναφορά.pdf")
    whose.check_read([{"storage_path": path}], "ann")
    for who, status in (("ann", 200), ("bob", 404)):
        as_role("Builder", who)
        assert (await client.post("/attachments/refresh-url", json={"storage_path": path})).status_code == status
    for other in ("people/ann/..", "people/ann/Α/../x", "people/ann/Α/x", "people/ann/a b", "people/ann/a\n", "people/ann/"):
        assert not whose.is_in(other, "people/ann")


async def test_a_model_hands_on_a_link_in_any_alphabet(caplog):
    link = (await storage_dal.upload_file(b"x", "Αναφορά.pdf", "application/pdf"))["signed_url"]
    messages = [AIMessage(content=f"[Αναφορά.pdf]({link})")]
    [shown], places = replace_signed_urls_with_placeholders(messages)
    assert "_αναφορά.pdf}}" in shown.content and expand_url_placeholders(shown.content, places) == messages[0].content
    links = extract_signed_urls_from_messages(messages)
    with caplog.at_level(logging.DEBUG):
        for written in (link[:-3] + "xxx", unquote(link)[:-3] + "xxx"):
            assert restore_signed_urls(f"[a]({written})", links) == f"[a]({link})"
    assert restore_signed_urls(f"[a]({link.replace('https', 'http')})", links).count("](") == 1
    assert "pdf" not in caplog.text


@pytest.mark.parametrize("letter", ["a", "α"])
async def test_a_very_long_name_is_cut_before_its_ending(folder, letter):
    path = (await storage_dal.upload_file(b"x", f"{letter * 400}.pdf", "application/pdf"))["path"]
    assert path.endswith(f"{letter}.pdf") and 250 < len(path.encode()) <= 255 and (folder / path).exists()


SENDS = {
    "a message": ("/export/message", {"json": {"markdown": "Hello", "format": "html"}}),
    "an attachment": ("/attachments/upload", {"files": {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}}),
    "a template": ("/templates/upload", {
        "files": {"file": ("a.docx", b"x", "application/octet-stream")}, "data": {"name": "A", "category": "report"},
    }),
    "a document": ("/rag/s-1/documents", {"files": {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}}),
}


@pytest.mark.parametrize("disk", [almost_full, not_writable])
@pytest.mark.parametrize("what", SENDS)
async def test_the_person_reads_that_the_disk_takes_no_file(client, as_role, fake_db, folder, monkeypatch, caplog, what, disk):
    as_role("SuperAdmin", "ann")
    fake_db.seed("rag_stores", {"id": "s-1", "name": "Docs"})
    disk(monkeypatch)
    path, request = SENDS[what]
    response = await client.post(path, **request)
    assert (response.status_code, response.json()) == (507, {"detail": FileNotStoredError().message})
    assert "disk is almost full" in caplog.text or "Permission denied" in caplog.text
    assert not [file for file in folder.rglob("*") if file.is_file()]


async def test_the_agent_is_told_that_the_disk_takes_no_file(tmp_path, monkeypatch):
    almost_full(monkeypatch)
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / names.own_name("report.pdf")).write_bytes(b"report")
    tools = {tool.name: tool for tool in file_download_tool.create_file_download_tools()}
    said = await tools["get_pdf_download_link"].ainvoke({"filename": "report.pdf"})
    assert said.startswith(FileNotStoredError().message) and "http" not in said


# -- from the upload to the one who reads -------------------------------------------------------------------------------------------------

async def test_a_document_of_a_knowledge_base_reaches_the_worker(client, fake_db):
    fake_db.seed("rag_stores", {"id": "s-1", "name": "Docs"})
    response = await client.post("/rag/s-1/documents", files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")})
    assert response.status_code == 200, response.text
    [document] = fake_db.rows("rag_documents")
    assert await rag_extraction_task._download_document(document["storage_path"]) == b"%PDF-1.4"


async def a_new_address(client) -> tuple[list[str], bytes]:
    await local_files.write(PATH, PAGE)
    old = await storage_dal.get_signed_url(PATH, -1)
    sent = [{"storage_path": PATH}, {"signed_url": old}, {"signed_url": storage_dal.for_browser(old)}]
    return [(await client.post("/attachments/refresh-url", json=body)).json()["signed_url"] for body in sent], PAGE


async def an_export(client) -> tuple[list[str], bytes]:
    response = await client.post("/export/message", json={"markdown": "Hello", "format": "html"})
    return [response.json()["signed_url"]], b"document"


async def a_template(client) -> tuple[list[str], bytes]:
    made = (await client.post(
        "/templates/upload", data={"name": "A", "category": "report"}, files={"file": ("a.docx", b"template", "application/msword")},
    )).json()
    one = f"/templates/{made['id']}"
    answers = [made, (await client.get(one)).json(), (await client.patch(one, json={"name": "B"})).json()]
    return [answer["signed_url"] for answer in (*answers, *(await client.get("/templates")).json())], b"template"


@pytest.mark.parametrize("ask", [a_new_address, an_export, a_template])
async def test_a_browser_gets_a_link_of_its_own_address_that_opens(client, as_role, ask):
    """Both apps pass /api/ on to the backend without it."""
    as_role("SuperAdmin", "ann")
    links, content = await ask(client)
    for link in links:
        assert link.startswith(f"/api{ROUTE}")
        response = await client.get(link.removeprefix("/api"))
        assert (response.status_code, response.content) == (200, content)


@pytest.mark.parametrize("public,base", [("https://omen.example/api/", "https://omen.example/api"), ("", "http://127.0.0.1:3000/api")])
async def test_a_link_in_a_text_is_absolute(client, monkeypatch, public, base):
    monkeypatch.setenv("WEBHOOK_BASE_URL", public)
    stored = await storage_dal.upload_file(b"x", "a b.txt", "text/plain", folder="rag/ü")
    link = stored["signed_url"]
    assert link.startswith(f"{base}{ROUTE}rag/%C3%BC/")
    assert storage_dal.extract_storage_path_from_signed_url(link) == stored["path"]
    assert (await client.get(link.removeprefix(base))).content == b"x"


@pytest.mark.parametrize("url", ["", f"https://x.supabase.co{ROUTE}a?token=t", "https://omen.example/api/health", "data:,x"])
def test_any_other_link_stays_as_it_is(url):
    assert storage_dal.for_browser(url) == url


# -- who may read -------------------------------------------------------------------------------------------------------------------------

async def test_a_link_needs_no_sign_in_and_everything_else_does(client, monkeypatch, page):
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    assert (await client.get(page)).content == PAGE
    asked = await client.head(page)
    assert (asked.status_code, asked.content, asked.headers["content-length"]) == (200, b"", str(len(PAGE)))
    for other in ("/templates", "/storage/v1/object/sign", "/storage/v1/object/attachments/a", "/storage/v1/object/signed/a"):
        assert (await client.get(other)).status_code == 401


def token(path: str = PATH, expiry: int = 60) -> str:
    return local_files.sign(path, expiry)


def without_a_secret(monkeypatch) -> str:
    made = token()
    monkeypatch.setenv("JWT_SECRET", " ")
    return f"{PATH}?token={made}"


def with_another_storage(monkeypatch) -> str:
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    return f"{PATH}?token={token()}"


def longer(made: str) -> str:
    """The same token with another time in it."""
    expiry, _, signature = made.partition(".")
    return f"{int(expiry) + 3600}.{signature}"


REFUSED = {
    "expired": lambda _: f"{PATH}?token={token(expiry=-1)}",
    "changed": lambda _: f"{PATH}?token={token()[:-2]}xx",
    "made to last": lambda _: f"{PATH}?token={longer(token())}",
    "of another file": lambda _: f"{PATH}?token={token(PATH + 'x')}",
    "none": lambda _: PATH,
    "empty": lambda _: f"{PATH}?token=",
    "nonsense": lambda _: f"{PATH}?token=nonsense",
    "not ASCII": lambda _: f"{PATH}?token={quote('٣.é')}",
    "not UTF-8": lambda _: f"{PATH}?token=%ff%00.%ed%a0%80",
    "a very long number": lambda _: f"{PATH}?token={'9' * 9000}.x",
    "no such file": lambda _: f"gone.txt?token={token('gone.txt')}",
    "a folder": lambda _: f"people/ann?token={token('people/ann')}",
    "a name that no disk takes": lambda _: f"{'x' * 300}?token={token('x' * 300)}",
    "another bucket": lambda _: f"../other/{PATH}?token={token()}",
    "out of the folder": lambda _: f"%2e%2e/secret.txt?token={token('../secret.txt')}",
    "out of the folder, encoded": lambda _: f"..%2Fsecret.txt?token={token('../secret.txt')}",
    "absolute": lambda _: f"%2Fetc%2Fpasswd?token={token('/etc/passwd')}",
    "NUL": lambda _: f"a%00b?token={token(chr(0).join('ab'))}",
    "without a secret": without_a_secret,
    "with another storage": with_another_storage,
}


@pytest.mark.parametrize("why", REFUSED)
async def test_every_other_link_gets_the_same_answer(client, monkeypatch, tmp_path, page, why):
    (tmp_path / "secret.txt").write_bytes(b"secret")
    link = REFUSED[why](monkeypatch)
    start = ROUTE.replace("attachments", "other") if why == "another bucket" else ROUTE
    response = await client.get(start + link.removeprefix("../other/"))
    assert (response.status_code, response.json()) == (404, {"detail": "File not found"})


async def test_a_file_is_sent_from_the_disk_and_never_held_whole(client, monkeypatch, page):
    """A few slow readers of a large file would otherwise take all the memory of the backend."""
    async def whole(path):
        raise AssertionError("the whole file was read")

    monkeypatch.setattr(local_files, "read", whole)
    monkeypatch.setattr(local_files.Path, "read_bytes", whole)
    assert (await client.get(page)).content == PAGE
    part = await client.get(page, headers={"Range": "bytes=0-7"})
    assert (part.status_code, part.content) == (206, PAGE[:8])


async def test_a_link_lasts_an_hour(client, monkeypatch, page):
    now = time.time()
    for later, status in ((3590, 200), (3610, 404)):
        monkeypatch.setattr(local_files.time, "time", lambda: now + later)
        assert (await client.get(page)).status_code == status


async def test_without_a_secret_nothing_is_signed(client, as_role, monkeypatch, caplog):
    monkeypatch.setenv("JWT_SECRET", "")
    as_role("SuperAdmin", "ann")
    assert (await storage_dal.upload_file(b"x", "a.txt", "text/plain"))["signed_url"] == ""
    assert "JWT_SECRET is empty" in caplog.text
    assert (await client.post("/attachments/refresh-url", json={"storage_path": PATH})).status_code == 502


async def test_a_link_is_no_sign_in_and_a_sign_in_is_no_link(client, monkeypatch, page):
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    sign_in = jwt.encode(
        {"sub": "ann", "platform_role": "Admin", "auth_time": time.time(), "exp": time.time() + 60}, SECRET, "HS256",
    )
    assert (await client.get("/templates", headers={"Authorization": f"Bearer {sign_in}"})).status_code == 200
    assert (await client.get("/templates", headers={"Authorization": f"Bearer {token()}"})).status_code == 401
    assert (await client.get(f"{ROUTE}{PATH}?token={sign_in}")).status_code == 404


# -- what comes out -----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,kind", [
    ("page.html", "text/html; charset=utf-8"), ("a.svg", "image/svg+xml"), ("a.png", "image/png"), ("a.webp", "image/webp"),
    ("a.pdf", "application/pdf"), ("a.unknown", "application/octet-stream"), ("a", "application/octet-stream"),
])
async def test_a_file_is_saved_and_never_runs(client, name, kind):
    stored = await storage_dal.upload_file(PAGE, name, "text/html", folder="people/ann")
    response = await client.get(storage_dal.for_browser(stored["signed_url"]).removeprefix("/api"))
    assert response.status_code == 200 and response.content == PAGE
    assert {key: response.headers[key] for key in (
        "content-disposition", "x-content-type-options", "content-security-policy", "cache-control", "content-type",
    )} == {
        "content-disposition": f'attachment; filename="{name}"',
        "x-content-type-options": "nosniff",
        "content-security-policy": "sandbox; default-src 'none'",
        "cache-control": "private, no-store",
        "content-type": kind,
    }


@pytest.mark.parametrize("name", ['a"; filename="b.html', "a\rSet-Cookie: x=1", "Αναφορά.pdf", "a;b.pdf"])
async def test_a_name_says_nothing_else_to_the_browser(client, name):
    await local_files.write(name, b"x")
    response = await client.get(f"{ROUTE}{quote(name)}?token={token(name)}")
    assert response.content == b"x" and "set-cookie" not in response.headers
    assert response.headers["content-disposition"] == f"attachment; filename*=UTF-8''{quote(name, safe='')}"


@pytest.mark.parametrize("start", [ROUTE, ROUTE.replace("storage", "%73torage"), f"/api{ROUTE}", f"/{ROUTE}"])
def test_the_access_log_says_neither_the_token_nor_the_file(start):
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", f"{start}a.pdf?x=1&token=SECRET9", "1.1", 200), None,
    )
    MaskWebhookPathFilter().filter(record)
    assert record.getMessage() == '1.2.3.4:5 - "GET /storage/v1/object/sign/*** HTTP/1.1" 200'
    assert mask_path("/templates?token=a") == "/templates?token=a"


async def test_no_other_log_says_them(client, as_role, caplog):
    as_role("SuperAdmin", "ann")
    with caplog.at_level(logging.DEBUG):
        [link], _ = await an_export(client)
        path, _, query = link.removeprefix("/api").partition("?")
        await client.get(f"{path}?{query}")
        await client.get(f"{path}x?{query}")
    logged = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("app."))  # not the client of this test
    assert "GET /storage/v1/object/sign/***" in logged
    assert query.removeprefix("token=") not in logged and path.rsplit("/", 1)[1] not in logged


# -- another storage ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("address", ["https://x.supabase.co", "https://supabase-gateway.example.com", "http://gateway:8000", ""])
async def test_any_other_storage_is_asked_as_before(client, as_role, fake_db, folder, monkeypatch, address):
    asked = []
    signed = f"/object/sign/attachments/{PATH}?token=theirs"

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, request.url.path.removeprefix("/storage/v1/object/").split("/")[0]))
        return httpx.Response(200, json={"signedURL": signed, "Key": "a", "Id": "1"})

    async def opens(url):
        return True

    fake_db.storage = SyncStorageClient(
        "https://x.supabase.co/storage/v1/", {}, http_client=httpx.Client(transport=httpx.MockTransport(answer)),
    )
    monkeypatch.setattr(storage_dal, "_verify_signed_url", opens)
    monkeypatch.setenv("SUPABASE_URL", address)
    as_role("SuperAdmin", "ann")
    response = await client.post("/export/message", json={"markdown": "Hello", "format": "html"})
    assert response.json()["signed_url"].startswith(f"https://x.supabase.co{ROUTE}{PATH}?token=theirs")
    await storage_dal.download_file(PATH)
    await storage_dal.delete_file(PATH)
    assert [method for method, _ in asked] == ["POST", "POST", "GET", "DELETE"] and not folder.exists()
