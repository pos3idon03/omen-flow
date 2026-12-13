"""One person's run never gets another person's file: not by name, not by path, not between a question and its answer."""

import ast
import uuid
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool, ToolException
from langgraph.graph import START, MessagesState, StateGraph

from app.dal import storage_dal
from app.features.channels import attachment_fetcher, file_processor
from app.features.shared_files import names, whose
from app.features.tools import file_download_tool
from app.features.tools.loaders import mcp
from app.features.workflow.human_message import build_human_message
from app.graph.nodes import document_ingestion_node
from app.main import app
from app.utils import tool_usage_memory

REPOSITORY = Path(__file__).parents[4]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF = "application/pdf"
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
    assert f"know 'Αναφορά 2026.x' under the filename {'a' * 32}_Αναφορά_2026.x]" in content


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

    caplog.set_level("DEBUG", "app.features.channels.file_processor")
    page = fitz.open()
    page.new_page()
    pages = io.BytesIO()
    page.save(pages)

    async def quotes(*args, **kwargs):
        raise ConnectionError("salary of Ann")

    def no_address():
        return "http://salary.invalid:\x00"

    monkeypatch.setattr(file_processor, "get_documents_reader_url", no_address)
    monkeypatch.setattr(file_processor, "_extract_single_image", quotes)
    sent = [await send("ann", pages.getvalue(), "salary.pdf", PDF), await send("ann", b"x", "salary.docx", DOCX)]
    for attachment in sent:
        await file_processor.process_raw_attachment(attachment)
    await file_processor._process_pdf_llm_ocr(pages.getvalue(), "salary.pdf", "m", "k")
    await file_processor._process_pdf_llm_ocr(b"salary", "salary.pdf", "m", "k")
    monkeypatch.setattr(storage_dal, "download_file", quotes)
    await file_processor.process_raw_attachment(sent[0])

    said = [r.getMessage() for r in caplog.records if r.name == "app.features.channels.file_processor"]
    assert len(said) >= 5 and "salary" not in " ".join(said).lower()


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
@pytest.mark.parametrize("headers", [{"content-type": "application/json"}, {"content-type": "text/plain"}, {}])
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
    await office("t-1", "word_write", filename=name, text="changed")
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
    assert found and found <= names.FILE_ARGUMENTS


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
