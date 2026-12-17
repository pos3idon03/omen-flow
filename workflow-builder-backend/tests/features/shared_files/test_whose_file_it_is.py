"""One person's run never gets another person's file: not by name, not by path, not between a question and its answer."""

import ast
import asyncio
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool, ToolException
from langgraph.graph import START, MessagesState, StateGraph

from app.dal import storage_dal
from app.features.channels import (
    attachment_fetcher,
    document_extractor,
    file_processor,
    ocr_extractor,
    pdf_summarizer,
    voice_transcriber,
)
from app.features.shared_files import names, whose
from app.features.tools import file_download_tool, tool_playground
from app.features.tools.loaders import mcp
from app.features.workflow import agent_tester, node_tester, workflow_executor
from app.features.workflow.human_message import build_human_message
from app.graph.nodes import document_ingestion_node
from app.main import app
from app.utils import tool_usage_memory
from app.utils.errors import WorkflowBuilderError
from app.utils.run_thread import as_run

REPOSITORY = Path(__file__).parents[4]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF = "application/pdf"
read_excel = document_extractor.extract_excel_content  # the fixture below puts another one in its place
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture(autouse=True)
def stored(fake_db, fake_redis, monkeypatch, tmp_path):
    """The storage: path -> bytes. The shared folder is ``tmp_path / "shared"``."""
    files: dict[str, bytes] = {}

    async def sign(path, expiry=0):
        return f"https://storage.example/storage/v1/object/sign/attachments/{path}?token=t"

    async def download(path):
        return files[path]

    (tmp_path / "shared").mkdir()
    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path / "shared"))
    monkeypatch.setenv("DOWNLOAD_FILE_WAIT_RETRIES", "0")
    monkeypatch.setattr(storage_dal, "_sync_upload", lambda path, data, *a: files.__setitem__(path, data))
    monkeypatch.setattr(storage_dal, "_create_signed_url_with_retry", sign)
    monkeypatch.setattr(storage_dal, "download_file", download)
    monkeypatch.setattr("app.features.channels.document_extractor.extract_excel_content", lambda data, name: data.decode())
    return files


@pytest.fixture
def send(client, as_role):
    async def upload(who: str, content: bytes, name: str = "report.xlsx", kind: str = XLSX) -> dict:
        as_role("Builder", who)
        response = await client.post("/attachments/upload", files={"file": (name, content, kind)})
        assert response.status_code == 200, response.text
        return response.json()["attachment"]

    return upload


@pytest.fixture
async def office(monkeypatch):
    """Word as the loader gives it: a stand-in for the service, which knows the files of the folder by their names."""
    folder = names.get_shared_files_dir

    async def write(runtime=None, **args):
        Path(folder(), args["filename"]).write_text(args["text"])
        return [{"type": "text", "text": f"Created '{args['filename']}'."}], None

    async def read(runtime=None, **args):
        try:
            return Path(folder(), args["filename"]).read_text(), None
        except FileNotFoundError:
            raise ToolException(f"{args['filename']} not found")

    def tool(name, call, *arguments):
        schema = {"type": "object", "properties": {a: {"type": "string"} for a in arguments}, "required": list(arguments)}
        return StructuredTool(
            name=name, description=name, args_schema=schema, coroutine=call, response_format="content_and_artifact",
        )

    class Client:
        def __init__(self, connections):
            pass

        async def get_tools(self):
            return [tool("write", write, "filename", "text"), tool("read", read, "filename")]

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient", Client)
    tools = {t.name: t for t in [*await mcp.load_word_toolkit({}), *file_download_tool.create_file_download_tools()]}

    async def step(state: MessagesState, config: RunnableConfig) -> dict:
        name, args = config["configurable"]["wanted"]
        return {"messages": [("ai", str(await tools[name].ainvoke(args)))]}

    inner = StateGraph(MessagesState).add_node("step", step).add_edge(START, "step").compile()

    async def agent(state: MessagesState) -> dict:  # like an agent, which works in a graph of its own
        return {"messages": (await inner.ainvoke({"messages": []}, {"recursion_limit": 9}))["messages"]}

    graph = StateGraph(MessagesState).add_node("agent", agent).add_edge(START, "agent").compile()

    async def use(thread: str, name: str, **args: str) -> str:
        config = {"configurable": {"thread_id": thread, "wanted": (name, args)}}
        return (await graph.ainvoke({"messages": []}, config))["messages"][-1].content

    return use


def called(attachment: dict) -> str:
    return names.upload_name(attachment["storage_path"], attachment["original_name"])


async def begin(thread: str, *attachments: dict) -> None:
    """A run on ``thread`` begins with these files, as each kind of run does."""
    await as_run({"configurable": {"thread_id": thread}}, asyncio.to_thread(names.give, list(attachments)))


# -- uploads ----------------------------------------------------------------------------------------------------

async def test_two_uploads_with_one_name_never_meet(send, tmp_path):
    ann, ben = await send("ann", b"Ann"), await send("ben", b"Ben")
    assert ann["original_name"] == ben["original_name"] == "report.xlsx"
    for attachment, text in ((ann, "Ann"), (ben, "Ben")):
        assert (await file_processor.process_raw_attachment(attachment))["extracted_text"] == text
        assert (tmp_path / "shared" / called(attachment)).read_text() == text
    assert ann["storage_path"].startswith("people/ann/") and ben["storage_path"].startswith("people/ben/")


async def test_what_is_read_comes_from_the_storage(send, tmp_path):
    """The shared folder is open to every tool, so what lies there under the same name is not the upload."""
    attachment = await send("ann", b"real")
    for name in ("report.xlsx", called(attachment)):
        (tmp_path / "shared" / name).write_text("exchanged")
    assert (await file_processor.process_raw_attachment(attachment))["extracted_text"] == "real"


@pytest.mark.parametrize("kind,mime", [("excel", XLSX), ("image", "image/png"), ("pdf", PDF)])
def test_the_model_is_told_the_name_that_the_tools_know(kind, mime):
    path = f"people/ann/{kind}/{'a' * 32}_2026.x"
    content = build_human_message(
        "Go", [{"file_type": kind, "mime_type": mime, "original_name": "Αναφορά 2026.x", "storage_path": path}],
    ).content
    name = names.upload_name(path, "Αναφορά 2026.x")
    assert name.endswith("_Αναφορά_2026.x") and f"know 'Αναφορά 2026.x' under the filename {name}]" in content


@pytest.mark.parametrize("more", [{"extracted_text": "a,b"}, {"long_document": True, "total_pages": 60, "extracted_text": "a,b"}])
def test_a_csv_has_a_name_for_the_tools_and_another_text_file_has_none(more):
    """The tools for Excel open a .csv, so the rows need not be copied by hand."""
    def content(name):
        path = f"people/ann/text/{'a' * 32}_{name}"
        sent = {"file_type": "text", "mime_type": "text/csv", "original_name": name, "storage_path": path, **more}
        return build_human_message("Go", [sent]).content, names.upload_name(path, name)

    text, name = content("Orders.CSV")
    assert f"know 'Orders.CSV' under the filename {name}]" in text
    assert "under the filename" not in content("notes.txt")[0]


async def test_a_path_with_the_random_part_of_another_upload_opens_nothing(office, send):
    """The path lies in the folder of the sender, so the owner check lets it through."""
    anns = await send("ann", b"Ann's", "a.docx", DOCX)
    path = anns["storage_path"].replace("people/ann/", "people/ben/")
    whose.check_read([{"storage_path": path}], "ben")
    bens = {**anns, "storage_path": path}
    await begin("t-2", bens)
    for name in (called(bens), called(anns)):
        assert "not found" in await office("t-2", "word_read", filename=name)


async def test_a_file_of_a_bot_has_an_owner_and_a_name_of_its_own(monkeypatch, stored):
    import httpx

    real = httpx.AsyncClient

    def answer(request):
        if "getFile" in request.url.path:
            return httpx.Response(200, json={"result": {"file_path": "d/1"}})
        return httpx.Response(200, content=b"sent")

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer)))
    message = {"document": {"file_id": "f", "file_name": "report.xlsx", "mime_type": XLSX}}
    folders = {}
    for channel in ({"id": "c-1", "user_id": None}, {"id": "c-2", "user_id": "ann"}):
        [sent] = await attachment_fetcher.fetch_telegram_attachments("1:a", message, folder=whose.folder_of_channel(channel))
        folders[channel["id"]] = sent["storage_path"].rsplit("/", 2)[0]
        assert sent["extracted_text"] == "sent" and Path(names.get_shared_files_dir(), called(sent)).exists()
    assert folders == {"c-1": "channels/c-1", "c-2": "people/ann"} and len(stored) == 2


async def test_the_log_holds_no_name_and_no_text_of_a_file(send, monkeypatch, caplog):
    """Each way to read a file breaks, with an exception that quotes the file."""
    import io

    import fitz
    import litellm

    caplog.set_level("DEBUG")
    page = fitz.open()
    page.new_page()
    pages = io.BytesIO()
    page.save(pages)

    async def quotes(*args, **kwargs):
        raise ConnectionError("salary of Ann")

    def breaks(*args, **kwargs):
        raise ConnectionError("salary of Ann")

    def no_address():
        return "http://salary.invalid:\x00"

    for module in (file_processor, ocr_extractor):
        monkeypatch.setattr(module, "get_documents_reader_url", no_address)
    monkeypatch.setattr(file_processor, "_extract_single_image", quotes)
    sent = [await send("ann", pages.getvalue(), "salary.pdf", PDF), await send("ann", b"x", "salary.docx", DOCX)]
    for attachment in sent:
        await file_processor.process_raw_attachment(attachment)
    await file_processor._process_pdf_llm_ocr(pages.getvalue(), "salary.pdf", "m", "k")
    await file_processor._process_pdf_llm_ocr(b"salary", "salary.pdf", "m", "k")

    for name in ("openpyxl.load_workbook", "pptx.Presentation", "docx.Document", "fitz.open"):
        monkeypatch.setattr(name, breaks)
    for read in (read_excel, document_extractor.extract_powerpoint_text, document_extractor.extract_pdf_text,
                 document_extractor.extract_docx_text):
        assert "Could not extract" in read(b"salary", "salary.x")
    await pdf_summarizer.summarize_pdf_batches(b"salary", "salary.pdf")
    await pdf_summarizer._summarize_batch("salary", 1, 1, 1, "salary.pdf", SimpleNamespace(ainvoke=quotes))
    monkeypatch.setattr(litellm, "acompletion", quotes)
    monkeypatch.setattr(litellm, "atranscription", quotes)
    monkeypatch.setenv("OCR_LLM_MODEL", "openai/m")
    await ocr_extractor.extract_text_from_image(b"x", "salary.png")
    await ocr_extractor.extract_text_with_ocr_api(b"x", "salary.png", "mistral/\x00", "k", "http://salary.invalid:\x00")
    await voice_transcriber.transcribe_audio(b"x", "salary.mp3")

    monkeypatch.setattr(storage_dal, "download_file", quotes)
    await file_processor.process_raw_attachment(sent[0])
    monkeypatch.setattr(file_processor, "process_raw_attachment", quotes)
    await workflow_executor._ensure_attachments_processed(sent, "wf-1", "ann")

    said = [r.getMessage() for r in caplog.records if r.name.startswith("app.")]
    assert {r.name.rsplit(".", 1)[1] for r in caplog.records if r.name.startswith("app.")} >= {
        "file_processor", "document_extractor", "ocr_extractor", "pdf_summarizer", "voice_transcriber", "workflow_executor",
    }
    assert [line for line in said if "salary" in line.lower()] == []


# -- what a client sends ----------------------------------------------------------------------------------------

ANNS = f"people/ann/pdf/{'a' * 32}_offer.pdf"
FOREIGN = {
    "a path of somebody else": {"storage_path": ANNS},
    "a way out of the own folder": {"storage_path": f"people/ben/../ann/pdf/{'a' * 32}_offer.pdf"},
    "an escaped way out": {"storage_path": f"people/ben/%2e%2e/ann/pdf/{'a' * 32}_offer.pdf"},
    "a path without an owner": {"storage_path": "pdf/offer.pdf"},
    "a file of a run": {"storage_path": f"agent-outputs/t-1/pdf/{'a' * 32}_offer.pdf"},
    "a path that is no text": {"storage_path": ["people/ben/x"]},
    "a name in the shared folder": {"shared_filename": "offer.pdf"},
    "a document of the reader": {"document_id": "d" * 32},
}


def request_with(attachment: dict) -> dict:
    """A request that is complete, so only its attachment can be what is refused."""
    described = {"file_url": "https://x", "file_type": "pdf", "mime_type": PDF, "original_name": "offer.pdf"}
    return {"workflow_id": "wf-1", "message": "go", "thread_id": "t-1", "attachments": [{**described, **attachment}]}


def _routes_that_take_files():
    """Every route with attachments in its body, also one that is new."""
    schema = app.openapi()
    refs = schema["components"]["schemas"]

    def takes(node, seen=()):
        if isinstance(node, list):
            return any(takes(n, seen) for n in node)
        if not isinstance(node, dict):
            return False
        if {"attachments", "input_attachments"} & set(node.get("properties", {})):
            return True
        ref = node.get("$ref", "").rsplit("/", 1)[-1]
        return (ref and ref not in seen and takes(refs[ref], (*seen, ref))) or any(takes(v, seen) for v in node.values())

    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            if takes(operation.get("requestBody", {})):
                yield method.upper(), path


ROUTES = sorted(_routes_that_take_files())


def test_the_routes_that_take_files_are_found():
    assert {("POST", "/runs/start"), ("POST", "/runs/resume"), ("POST", "/agents/{agent_id}/chat/stream"),
            ("POST", "/tools/{tool_id}/playground"), ("POST", "/simulator/suites")} <= set(ROUTES)


@pytest.mark.parametrize("role", ["Builder", "SuperAdmin"])
@pytest.mark.parametrize("method,path", ROUTES)
async def test_no_route_takes_a_file_of_somebody_else(client, as_role, fake_redis, method, path, role):
    as_role(role, "ben")
    url = path.replace("{", "").replace("}", "")
    for key in ("attachments", "input_attachments"):
        body = {"message": "go", "scenarios": [{key: [{"storage_path": ANNS}]}], key: [{"storage_path": ANNS}]}
        response = await client.request(method, url, json=body)
        assert response.status_code == 422 and "not one of your uploads" in response.text
    assert fake_redis.jobs == []


@pytest.mark.parametrize("sent", FOREIGN.values(), ids=FOREIGN)
@pytest.mark.parametrize("headers", [{"content-type": "application/json"}, {"content-type": "text/plain"}, {},
                                     {"content-type": "application/x-www-form-urlencoded+json"}])
async def test_no_way_to_name_it_is_taken(client, as_role, fake_redis, sent, headers):
    import json

    as_role("Builder", "ben")
    body = json.dumps(request_with(sent)).encode()
    response = await client.post("/runs/start", content=body, headers=headers)
    assert response.status_code == 422 and "not one of your uploads" in response.text
    assert fake_redis.jobs == []


async def test_the_own_upload_is_taken(send, client, fake_redis):
    attachment = await send("ben", b"Ben")
    response = await client.post("/runs/start", json=request_with(attachment))
    assert response.status_code == 200, response.text
    assert len(fake_redis.jobs) == 1


@pytest.mark.parametrize("sent,status", [
    ({"storage_path": ANNS}, 200),
    ({"storage_path": ANNS.replace("offer", "salary")}, 422),
    ({"storage_path": ANNS, "document_id": "d" * 32}, 422),
])
async def test_a_test_suite_keeps_the_files_that_it_has(client, as_role, fake_db, sent, status):
    """Another Builder may change it, and leave in it what its author attached. They add only files of their own."""
    def scenario(attachment: dict) -> dict:
        return {"name": "S", "input_message": "go", "input_attachments": request_with(attachment)["attachments"]}

    held, other = scenario({"storage_path": ANNS}), str(uuid.uuid4())
    fake_db.seed("simulator_test_suites", {"id": "s-1", "name": "Old", "entity_id": "wf-1", "scenarios": [held]})
    fake_db.seed("simulator_test_suites", {"id": other, "name": "Other", "entity_id": "wf-1", "scenarios": []})
    as_role("Builder", "ben")
    body = {"name": "New", "scenarios": [held, scenario(sent)]}
    response = await client.put("/simulator/suites/s-1", json=body)
    assert response.status_code == status, response.text
    assert fake_db.rows("simulator_test_suites")[0]["name"] == ("New" if status == 200 else "Old")
    assert (await client.put(f"/simulator/suites/{other}", json=body)).status_code == 422, "only that one has it"
    assert (await client.post("/simulator/suites", json=body)).status_code == 422


# -- new addresses ----------------------------------------------------------------------------------------------

@pytest.fixture
def renew(client, as_role):
    async def ask(who: str, path: str, role: str = "Builder", by: str = "storage_path") -> int:
        as_role(role, who)
        value = path if by == "storage_path" else (
            f"https://any.example/storage/v1/object/sign/attachments/{path}?token=old"
        )
        return (await client.post("/attachments/refresh-url", json={by: value})).status_code

    return ask


@pytest.mark.parametrize("by", ["storage_path", "signed_url"])
async def test_an_upload_gets_a_new_address_for_its_owner_and_administrators(send, renew, by):
    path = (await send("ann", b"Ann"))["storage_path"]
    assert await renew("ann", path, by=by) == 200
    assert await renew("ben", path, by=by) == 404
    assert await renew("ben", path, "Admin", by=by) == 200


@pytest.mark.parametrize("by", ["storage_path", "signed_url"])
async def test_a_file_of_a_run_gets_one_for_those_who_may_read_the_conversation(office, stored, fake_db, renew, by):
    fake_db.seed("conversation_owners", {"thread_id": "t-1", "user_id": "ann"})
    await office("t-1", "word_write", filename="made.docx", text="x")
    await office("t-1", "get_document_download_link", filename="made.docx")
    [path] = stored
    assert path.startswith("agent-outputs/t-1/document/")
    assert [await renew(who, path, by=by) for who in ("ann", "ben")] == [200, 404]
    assert await renew("ben", path, "Admin", by=by) == 200


@pytest.mark.parametrize("path", [
    "pdf/old.pdf", f"channels/c-1/pdf/{'a' * 32}_a.pdf", "agent-outputs/excel/old.xlsx", "agent-outputs/nobody=/file/a.pdf",
    "people/ben/../ann/a.pdf", "people/ben/%2e%2e/ann/a.pdf", "people/ben//a.pdf", "people/benjamin/a.pdf", "people/ben", "rag/s/a.pdf",
    "people/ben/a.pdf?x=/../../ann", "people/ben/..%2fann%2fa.pdf", "people/ben/\\..\\ann", "templates/a.docx",
])
async def test_any_other_path_is_not_there(renew, path):
    assert await renew("ben", path) == 404


@pytest.mark.parametrize("path", ["../other-bucket/a.pdf", "people/ann/../../x"])
async def test_not_even_an_administrator_leaves_the_folder(renew, path):
    assert await renew("eve", path, "SuperAdmin") == 404


# -- files of runs ----------------------------------------------------------------------------------------------

async def test_runs_that_use_one_name_do_not_meet(office, stored):
    await office("t-1", "word_write", filename="report.docx", text="Ann's")
    assert "not found" in await office("t-2", "word_read", filename="report.docx")
    assert await office("t-2", "word_write", filename="report.docx", text="Ben's") == str(
        [{"type": "text", "text": "Created 'report.docx'."}])
    assert await office("t-1", "word_read", filename="report.docx") == "Ann's"
    assert (await office("t-2", "get_document_download_link", filename="report.docx")).startswith("[report.docx](")
    assert list(stored.values()) == [b"Ben's"]
    assert await office("t-1", "word_read", filename="report.docx") == "Ann's", "and it is not deleted either"


async def test_the_link_tool_gives_no_file_of_another_run(office, stored):
    await office("t-1", "word_write", filename="report.docx", text="Ann's")
    [on_disk] = [p.name for p in Path(names.get_shared_files_dir()).iterdir()]
    for name in ("report.docx", on_disk):
        with pytest.raises(FileNotFoundError):
            await office("t-2", "get_document_download_link", filename=name)
        assert "not found" in await office("t-2", "word_read", filename=name)
    assert stored == {}


async def test_each_conversation_changes_a_copy_of_its_own(office, stored, send):
    attachment = await send("ann", b"upload", "a.docx", DOCX)
    name = called(attachment)
    for thread in ("t-1", "t-2"):
        await begin(thread, attachment)
    await office("t-1", "word_write", filename=name, text="changed")
    await begin("t-1", attachment)  # a job is tried again
    assert await office("t-1", "word_read", filename=name) == "changed"
    assert await office("t-2", "word_read", filename=name) == "upload"
    link = await office("t-1", "get_document_download_link", filename=name)
    assert link.startswith("[a.docx](") and b"changed" in stored.values()
    assert await office("t-1", "word_read", filename=name) == "changed", "the next request goes on with it"
    assert Path(names.get_shared_files_dir(), name).read_text() == "upload", "the upload is neither changed nor deleted"


async def test_what_was_approved_cannot_be_exchanged_meanwhile(office, send):
    """The question names the file. Whatever others do until the answer comes, the action finds the same content."""
    attachment = await send("ann", b"approved", "a.docx", DOCX)
    name = called(attachment)
    await begin("t-1", attachment)
    assert await office("t-1", "word_read", filename=name) == "approved"  # and now the run waits

    await send("ben", b"other", "a.docx", DOCX)  # somebody else uploads the same name
    await send("ann", b"other", "a.docx", DOCX)  # the same person does
    await office("t-2", "word_write", filename=name, text="other")  # another run changes "the same" file
    await file_processor.process_raw_attachment({**attachment, "file_type": "image", "extracted_text": None})  # a job is tried again

    assert await office("t-1", "word_read", filename=name) == "approved"


async def test_a_job_that_is_tried_again_does_not_undo_a_change(office, send):
    attachment = await send("ann", b"upload")
    await office("t-1", "word_write", filename=called(attachment), text="changed")
    await file_processor.process_raw_attachment(attachment)
    assert await office("t-1", "word_read", filename=called(attachment)) == "changed"


@pytest.mark.parametrize("uri,own", [
    ("file:///workdir/a.docx", True), ("file:////workdir/a.docx", True), ("a.docx", True), ("file:///workdir/../etc/passwd", True),
    ("FILE:///workdir/a.docx", True), ("https://example.com/a.docx", False),
])
def test_an_address_for_markitdown_leads_to_the_own_file(uri, own):
    assert (f"/{names._tag()}_" in names._own_uri(uri)) == own


async def test_a_converted_address_gets_a_name_of_the_run():
    """Without a name the PDF service takes the one in the address, which another run can have too."""
    known = {"url": {}, "output_filename": {}}
    made = names._own_arguments({"url": "https://example.com/x/Offer%201.docx?t=1"}, known)
    assert made["output_filename"] == names._with_tag("Offer 1.pdf")


def test_every_argument_that_names_a_file_is_known():
    """A new argument of a service would reach the files of everybody, so it must be added to ``FILE_ARGUMENTS``."""
    found = set()
    for server in REPOSITORY.glob("*-mcp/src/*/server.py"):
        for node in ast.walk(ast.parse(server.read_text())):
            if isinstance(node, ast.AsyncFunctionDef):
                found |= {a.arg for a in node.args.args if any(w in a.arg for w in ("file", "path", "uri", "workbook_name"))}
    for schemas in REPOSITORY.glob("*-mcp/src/*/schemas.py"):  # what can stand inside an argument
        for node in ast.walk(ast.parse(schemas.read_text())):
            if isinstance(node, ast.ClassDef):
                fields = [f.target.id for f in node.body if isinstance(f, ast.AnnAssign)]
                found |= {f for f in fields if f.endswith(("filename", "_path", "uri"))}
    assert "image_path" in found and found <= names.FILE_ARGUMENTS


async def test_an_image_inside_an_argument_is_one_of_the_own_files():
    slides = [{"title": "T", "image_path": "/workdir/a b.png", "parts": [{"image_path": "c.png"}, {"image_path": None}]}]
    sheets = [{"name": "S", "data": [{"image_path": "a.png", "filename": "b.docx"}]}]
    made = names._own_arguments({"filename": "d.pptx", "slides": slides, "sheets": sheets, "image_path": "e.png"}, {})
    own = names._with_tag
    assert made["slides"] == [
        {"title": "T", "image_path": own("a_b.png"), "parts": [{"image_path": own("c.png")}, {"image_path": None}]},
    ]
    assert made["image_path"] == own("e.png")
    assert made["sheets"] == sheets, "the rows of a table are no names of files"
    assert slides[0]["image_path"] == "/workdir/a b.png", "a reviewer still sees what the agent wrote"


async def test_a_run_opens_only_the_uploads_that_it_was_sent(office, send, stored):
    """Whoever knows the name of an upload of somebody else still does not get it."""
    attachment = await send("ann", b"Ann's", "a.docx", DOCX)
    await begin("t-1", attachment)
    assert await office("t-1", "word_read", filename=called(attachment)) == "Ann's"
    assert "not found" in await office("t-2", "word_read", filename=called(attachment))
    with pytest.raises(FileNotFoundError):
        await office("t-2", "get_document_download_link", filename=called(attachment))
    assert not any(path.startswith("agent-outputs") for path in stored)


PICTURE = ("logo.png", "image/png")


@pytest.mark.parametrize("name,upload,arguments", [
    ("powerpoint_design_presentation", PICTURE, lambda file: {"slides": [{"type": "grid", "rows": [[{"kind": "image", "image_path": file}]]}]}),
    ("powerpoint_design_presentation", PICTURE, lambda file: {"slides": [], "theme": {"main": "#112233", "image_path": file}}),
    ("powerpoint_revise_presentation", PICTURE, lambda file: {"changes": [{"number": 2, "slide": {"rows": [[{"image_path": file}]]}}]}),
    ("powerpoint_revise_presentation", PICTURE, lambda file: {"changes": [{"action": "set", "theme": {"image_path": file}}]}),
    ("word_design_document", PICTURE, lambda file: {"parts": [{"type": "cover", "image_path": file}]}),
    ("word_design_document", PICTURE, lambda file: {"parts": [{"type": "two_columns", "sides": [{"text": "x"}, {"image_path": file}]}]}),
    ("word_revise_document", PICTURE, lambda file: {"changes": [{"action": "insert", "after": 0, "part": {"type": "image", "image_path": file}}]}),
    ("pdf_design_pdf", PICTURE, lambda file: {"pages": [{"parts": [{"kind": "gallery", "pictures": [{"image_path": file}]}]}]}),
    ("pdf_design_pdf", PICTURE, lambda file: {"pages": [{"parts": [{"kind": "row", "parts": [{"people": [{"image_path": file}]}]}]}]}),
    ("pdf_revise_pdf", PICTURE, lambda file: {"changes": [{"action": "set", "theme": {"image_path": file}}]}),
    ("excel_design_workbook", ("sales.csv", "text/csv"), lambda file: {"sheets": [{"rows": [[{"kind": "table", "source_filename": file}]]}]}),
    ("excel_design_workbook", ("sales.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"), lambda file: {"sheets": [{"rows": [[{"kind": "table", "source_filename": file}]]}]}),
    ("excel_design_workbook", PICTURE, lambda file: {"sheets": [], "theme": {"image_path": file}}),
    ("excel_revise_workbook", ("sales.csv", "text/csv"), lambda file: {"changes": [{"sheet": {"rows": [[{"source_filename": file}]]}}]}),
    ("excel_revise_workbook", ("sales.csv", "text/csv"), lambda file: {"changes": [{"number": 1, "block": {"source_filename": file}}]}),
])
async def test_a_designed_file_opens_only_the_files_of_its_conversation(send, name, upload, arguments):
    """Its plan holds the names of pictures and of tables of data deep inside its arguments."""
    def files(value) -> list[str]:
        inner = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
        here = [value[key] for key in ("image_path", "source_filename") if key in value] if isinstance(value, dict) else []
        return [*here, *(path for one in inner for path in files(one))]

    async def draw(runtime=None, **plan):
        [path] = files(plan)
        file = Path(names.get_shared_files_dir(), path)
        return file.read_bytes() if file.is_file() else b"no such file"

    tool = StructuredTool(name=name, description="d", args_schema={"type": "object", "properties": {}}, coroutine=draw)
    names.keep_to_own_files(tool)
    attachment = await send("ann", b"\x89PNG\r\n\x1a\n Ann's" if upload is PICTURE else b"area,Ann's\nAttica,3\n", *upload)
    await begin("t-1", attachment)

    async def open_it(thread: str) -> bytes:
        return await as_run({"configurable": {"thread_id": thread}}, tool.coroutine(filename="made.x", **arguments(called(attachment))))

    assert b"Ann's" in await open_it("t-1")
    assert await open_it("t-2") == b"no such file"


def test_a_column_called_like_an_argument_stays_as_it_is():
    plan = {"sheets": [{"rows": [[{"kind": "table", "columns": [{"name": "source_filename"}], "rows": [["a.csv"]]}]]}]}
    assert names._own_inside(plan) == plan


async def test_the_playground_of_a_tool_opens_no_other_upload(office, send):
    attachment = await send("ann", b"Ann's", "a.docx", DOCX)
    assert "not found" in await office("playground-word-1", "word_read", filename=called(attachment))


class Asked(Exception):
    pass


@pytest.fixture
def begun(monkeypatch, fake_db):
    """Each kind of run, up to where its graph would begin: which files it can open then."""
    opened: list[str] = []

    def graph(*args, **kwargs):
        opened.extend(p.name for p in Path(names.get_shared_files_dir()).iterdir() if p.name.startswith("r"))
        raise Asked

    async def nothing(*args, **kwargs):
        return None

    async def compiled(workflow_id):
        return None, {"nodes": []}

    async def node(config):
        return nothing

    for name in ("create_agent_node", "_compile_agent_graph", "_save_message", "_retrieve_soul_context_safe"):
        monkeypatch.setattr(agent_tester, name, nothing)
    monkeypatch.setattr(agent_tester, "_stream_graph_events", graph)
    monkeypatch.setattr(workflow_executor, "_get_or_compile", compiled)
    monkeypatch.setattr(workflow_executor, "_take_message", graph)
    monkeypatch.setattr(node_tester, "create_agent_node", node)
    monkeypatch.setattr(node_tester, "_build_initial_state", graph)
    monkeypatch.setattr(tool_playground, "get_system_llm_config", nothing)
    monkeypatch.setattr(tool_playground, "_load_tool_from_config", nothing)
    monkeypatch.setattr(tool_playground, "_build_playground_llm", lambda *_, **__: None)
    monkeypatch.setattr(tool_playground, "_generate_plan", graph)
    fake_db.seed("tools", {"id": "w-1", "name": "Word", "tool_type": "mcp"})
    fake_db.seed("standalone_agents", {"id": "a-1", "name": "Writer", "config": {}})
    fake_db.seed("nodes", {"id": "n-1", "name": "Writer", "node_type": "agent", "config": {}})
    return opened


def stream(events):
    async def run():
        async for _ in events:
            pass
    return run()


RUNS = {
    "workflow": lambda sent, who: workflow_executor.execute_workflow("wf-1", "go", "t-1", sent, who),
    "queue": lambda sent, who: workflow_executor.execute_workflow_to_stream("r-1", "wf-1", "go", "t-1", sent, who),
    "agent": lambda sent, who: stream(agent_tester.run_standalone_agent_stream("a-1", "go", "t-1", sent, who)),
    "node": lambda sent, who: stream(node_tester.run_agent_node_test_stream("n-1", "go", sent, who)),
}


TESTS = {
    "playground": lambda sent, who: tool_playground.run_playground("w-1", "go", attachments=sent),
}


@pytest.mark.parametrize("kind", RUNS | TESTS)
async def test_a_run_begins_with_the_files_it_was_sent(begun, send, kind):
    attachment = await send("ann", b"Ann's")
    try:
        await (RUNS | TESTS)[kind]([attachment], "ann")
    except Asked:
        pass
    assert [name.split("_", 1)[1] for name in begun] == [called(attachment)]


@pytest.mark.parametrize("kind", RUNS)
async def test_a_run_reads_no_file_of_somebody_else(begun, send, monkeypatch, kind):
    """The route has refused it already. This is for a way into a run that does not ask the route."""
    attachment = await send("ann", b"Ann's")
    read: list[str] = []

    async def download(path):
        read.append(path)

    monkeypatch.setattr(storage_dal, "download_file", download)
    try:
        await RUNS[kind]([attachment], "ben")
    except WorkflowBuilderError as refused:
        assert "not one of your uploads" in refused.message
    assert begun == read == []


async def test_the_test_of_a_node_knows_who_sent_the_file(client, send, begun, monkeypatch):
    attachment = await send("ann", b"Ann's")
    monkeypatch.setattr(node_tester, "_build_initial_state", lambda *args, **kwargs: {"messages": []})
    body = {"message": "go", "attachments": [attachment]}
    response = await client.post("/workflows/wf-1/nodes/n-1/test/stream", json=body)
    assert response.status_code == 200 and '"type": "done"' in response.text


# -- files that a text names -----------------------------------------------------------------------------------

@pytest.fixture
def ingest(monkeypatch, fake_db, stored):
    read: list[str] = []

    async def embedded(chunks, *args, **kwargs):
        read.extend(str(c) for c in chunks)
        return len(chunks)

    monkeypatch.setattr(document_ingestion_node, "embed_and_store_chunks", embedded)

    async def run(text: str, **state) -> str:
        node = await document_ingestion_node.create_document_ingestion_node({"embedding_model": "ollama/e"})
        await node({"thread_id": str(uuid.uuid4()), "messages": [HumanMessage(text)], **state})
        return " ".join(read)

    return run


@pytest.mark.parametrize("state,found", [
    ({"requester_user_id": "ann"}, True), ({"requester_user_id": "ben"}, False), ({}, False), ({"channel_id": "c-1"}, False),
])
async def test_a_path_typed_into_a_message_gives_only_the_own_file(ingest, stored, state, found):
    path = f"people/ann/document/{'a' * 32}_notes.txt"
    stored[path] = b"the secret of Ann"
    assert ("the secret of Ann" in await ingest(f"Read [Attachment info: storage_path='{path}']", **state)) == found


async def test_a_bot_reads_what_was_sent_to_it(ingest, stored):
    path = f"channels/c-1/document/{'a' * 32}_notes.txt"
    stored[path] = b"sent to the bot"
    text = f"[Attachment info: storage_path='{path}', filename='notes.txt', mime_type='text/plain']"
    assert "sent to the bot" not in await ingest(text, channel_id="c-2")
    assert "sent to the bot" in await ingest(text, channel_id="c-1")


async def test_a_name_typed_into_a_message_gives_nothing(ingest, tmp_path):
    (tmp_path / "shared" / "notes.txt").write_text("the secret of Ann")
    assert await ingest("[PDF, shared_filename: notes.txt, uri: \"x\"]", requester_user_id="ben") == ""


async def test_both_files_with_one_name_are_read(ingest, stored):
    paths = [f"people/ann/document/{c * 32}_notes.txt" for c in "ab"]
    stored.update(zip(paths, (b"first words", b"second words"), strict=True))
    read = await ingest("\n".join(
        f"[Attachment info: storage_path='{p}', filename='notes.txt', mime_type='text/plain']" for p in paths
    ), requester_user_id="ann")
    assert "first words" in read and "second words" in read


# -- examples for the model -------------------------------------------------------------------------------------

async def test_the_arguments_of_one_conversation_are_no_examples_for_another():
    async def step(state: MessagesState, config: RunnableConfig) -> dict:
        if config["configurable"]["thread_id"] == "t-1":
            tool_usage_memory.record_success("writer", "word_read", {"filename": "the salary of Ann.docx"})
        return {"messages": [("ai", tool_usage_memory.format_few_shot_block("writer", ["word_read"]))]}

    graph = StateGraph(MessagesState).add_node("step", step).add_edge(START, "step").compile()
    said = [
        (await graph.ainvoke({"messages": []}, {"configurable": {"thread_id": t}}))["messages"][-1].content
        for t in ("t-1", "t-2")
    ]
    assert "salary" in said[0] and said[1] == ""
