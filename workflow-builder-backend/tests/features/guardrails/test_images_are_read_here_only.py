"""Where images are held back, no model reads them for the agent either. What nobody could read is told."""

from types import SimpleNamespace

import fitz
import pytest
from langchain_core.messages import HumanMessage

from app.features.channels import attachment_fetcher, file_processor, ocr_extractor
from app.features.rag.document_processor import extract_text
from app.features.workflow import agent_tester, node_tester, pdf_policy, workflow_executor, workflow_manager
from app.features.workflow.human_message import build_human_message
from app.graph.nodes import document_ingestion_node
from tests.features.approvals.agent_kit import agent_config, one_agent
from tests.features.approvals.conftest import agents, flow, run, team  # noqa: F401

ME = "dev-local-user"
NODE, WORKFLOW = "00000000-0000-0000-0000-0000000000e1", "00000000-0000-0000-0000-0000000000f1"
HELD = {"enabled": True, "pii_types": ["email"], "hold_back_images": True}
NOT_HELD = [
    None, {**HELD, "hold_back_images": False}, {"enabled": True, "pii_types": ["email"]},
    {**HELD, "enabled": False}, {**HELD, "apply_to_input": False},
]


def picture() -> bytes:
    image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 50, 70))
    image.clear_with(180)
    return image.tobytes("png")


def scan() -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_image(page.rect, stream=picture())
    document.new_page().insert_text((50, 80), "This page has text of its own. " * 2)
    return document.tobytes()


FILES = {"image": (picture(), "card.png", "image/png"), "scan": (scan(), "card.pdf", "application/pdf")}


@pytest.fixture
def asked(monkeypatch):
    """The models that were asked to read an image. Each of them can. No OCR runs on this server."""
    asked = []

    async def sees(**kwargs):
        asked.append(kwargs["model"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Seen by a model"))])

    async def model():
        return pdf_policy.ResolvedOcrLlm(model="openai/reader", api_key="k")

    monkeypatch.setattr("litellm.acompletion", sees)
    monkeypatch.setattr(pdf_policy, "resolve_llm_for_ocr", model)
    monkeypatch.setenv("OCR_LLM_MODEL", "openai/fallback")
    monkeypatch.setenv("DOCUMENTS_READER_URL", "")
    return asked


@pytest.fixture
def send(monkeypatch, tmp_path, fake_db, fake_redis):
    for key, value in {"SUPABASE_URL": "http://supabase-gateway:8000", "JWT_SECRET": "s" * 32, "FILE_STORAGE_DIR": str(tmp_path / "files"),
                       "SHARED_FILES_DIR": str(tmp_path / "shared"), "WEBHOOK_BASE_URL": "https://omen.example/api"}.items():
        monkeypatch.setenv(key, value)

    async def send(kind: str) -> dict:
        return (await file_processor.upload_file_only(*FILES[kind], folder=f"people/{ME}")).model_dump()

    return send


@pytest.fixture(params=["workflow", "agent", "node"])
def ask(request, fake_db, flow, agents, team, monkeypatch):  # noqa: F811
    """Send a file to an agent, in each way to run one. Returns what its model is given."""
    async def ask(sent: dict, mode: str | None, guard: dict | None) -> str:
        team.says("Done.")
        config = agent_config(guard={}, pdf_ocr_mode=mode)
        if request.param == "workflow":
            manifest = {**one_agent(config), "pii_guard_config": guard}

            async def get_manifest(workflow_id):
                return manifest

            monkeypatch.setattr(workflow_manager, "get_manifest", get_manifest)
            await flow.compile(manifest)
            await workflow_executor.execute_workflow("wf-1", "Go", "t-1", [sent], requester_user_id=ME)
        elif request.param == "agent":
            fake_db.rows("standalone_agents")[0]["config"] = {**config, "pii_guard_config": guard}
            _ = [e async for e in agent_tester.run_standalone_agent_stream("a-1", "Go", "t-1", [sent], ME)]
        else:
            fake_db.seed("workflows", {"id": WORKFLOW, "name": "A", "pii_guard_config": guard})
            fake_db.seed("nodes", {"id": NODE, "workflow_id": WORKFLOW, "name": "A", "node_type": "agent", "config": config})
            _ = [e async for e in node_tester.run_agent_node_test_stream(NODE, "Go", [sent], ME)]
        return str(team.model.seen[0])

    return ask


@pytest.mark.parametrize("mode", ["llm_ocr", "auto", "pymupdf", None])
@pytest.mark.parametrize("kind", FILES)
async def test_no_model_reads_it_and_the_agent_is_told(ask, send, asked, kind, mode):
    given = await ask(await send(kind), mode, HELD)
    assert asked == [] and "Seen by a model" not in given
    if kind == "image":
        assert "The file 'card.png' could not be read. Tell the user" in given and "image_url" not in given
    else:
        assert "these were not read: 1. Tell the user" in given and "This page has text of its own." in given


@pytest.mark.parametrize("guard", NOT_HELD)
@pytest.mark.parametrize(("kind", "mode", "model"), [
    ("image", "llm_ocr", "reader"), ("image", "auto", "reader"), ("image", None, "fallback"),
    ("scan", "llm_ocr", "reader"), ("scan", "auto", "reader"),
])
async def test_otherwise_a_model_reads_it_as_before(ask, send, asked, kind, mode, model, guard):
    given = await ask(await send(kind), mode, guard)
    assert set(asked) == {f"openai/{model}"} and "Seen by a model" in given and "not be read" not in given
    assert ("image_url" in given) is (kind == "image")


async def test_what_this_server_reads_in_an_image_is_given(ask, send, asked, monkeypatch):
    async def reads(*args):
        return "Text on the card"

    monkeypatch.setattr(ocr_extractor, "_ocr_via_documents_reader", reads)
    given = await ask(await send("image"), "llm_ocr", HELD)
    assert asked == [] and "Text on the card" in given and "could not be read" not in given


@pytest.fixture
def server_holds_back(monkeypatch):
    monkeypatch.setenv("PII_GUARD_ENABLED", "true")
    monkeypatch.setenv("PII_GUARD_HOLD_BACK_IMAGES", "true")


async def test_without_a_guard_of_its_own_that_of_the_server_counts(ask, send, asked, server_holds_back):
    assert "could not be read" in await ask(await send("image"), "llm_ocr", None) and asked == []


async def test_a_guard_of_its_own_wins_over_that_of_the_server(ask, send, asked, server_holds_back):
    assert "Seen by a model" in await ask(await send("image"), None, {"enabled": False}) and asked == ["openai/fallback"]


async def test_the_test_of_a_node_has_the_guard_of_its_workflow(fake_db, monkeypatch):
    built = {}

    async def node(config):
        built.update(config)
        raise ValueError

    fake_db.seed("workflows", {"id": WORKFLOW, "name": "A", "pii_guard_config": HELD})
    fake_db.seed("nodes", {"id": NODE, "workflow_id": WORKFLOW, "name": "A", "node_type": "agent", "config": {}})
    monkeypatch.setattr(node_tester, "create_agent_node", node)
    with pytest.raises(Exception, match="could not be started"):
        _ = [e async for e in node_tester.run_agent_node_test_stream(NODE, "Go")]
    assert built["pii_guard_config"] == HELD


async def test_while_the_guard_of_a_workflow_is_not_known_no_model_is_asked(send, asked, monkeypatch):
    async def away(workflow_id):
        raise ConnectionError

    monkeypatch.setattr(workflow_manager, "get_manifest", away)
    [read] = await workflow_executor._ensure_attachments_processed([await send("image")], "wf-1", ME)
    assert asked == [] and read["unread"]


# -- ways that know neither an agent nor a workflow: there the guard of the server counts -------------------------------


async def test_a_bot_reads_a_file_before_the_workflow_is_chosen(send, asked, server_holds_back):
    data, name, mime = FILES["image"]
    got = (await attachment_fetcher.process_file(data, name, mime, folder="channels/c-1")).model_dump()
    assert asked == [] and got["unread"]
    assert "could not be read" in build_human_message("Go", [got]).content


@pytest.mark.parametrize("held", [True, False])
def test_so_does_a_knowledge_base(asked, monkeypatch, held):
    monkeypatch.setenv("PII_GUARD_ENABLED", "true")
    monkeypatch.setenv("PII_GUARD_HOLD_BACK_IMAGES", str(held).lower())
    assert extract_text(*FILES["image"]) == ("" if held else "Seen by a model")
    assert bool(asked) is not held


# -- the node that puts files into the knowledge store of a run ---------------------------------------------------------


@pytest.mark.parametrize("guard", [HELD, {**HELD, "hold_back_images": False}])
async def test_the_node_for_documents_does_the_same(send, asked, monkeypatch, guard):
    async def embedded(chunks, *args, **kwargs):
        return len(chunks)

    monkeypatch.setattr(document_ingestion_node, "embed_and_store_chunks", embedded)
    path = (await send("image"))["storage_path"]
    node = await document_ingestion_node.create_document_ingestion_node({"embedding_model": "ollama/e", "pii_guard_config": guard})
    line = f"[Attachment info: storage_path='{path}', filename='card.png', mime_type='image/png']"
    done = await node({"thread_id": "t-9", "messages": [HumanMessage(line)], "requester_user_id": ME})
    said = done["messages"][0].content
    held = guard["hold_back_images"]
    assert bool(asked) is not held and ("1 image could not be read" in said) is held
