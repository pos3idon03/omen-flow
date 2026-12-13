"""What people ask, what agents answer and what files are called is in no log: ids, counts and lengths are."""

import logging
from contextlib import aclosing
from pathlib import Path
from types import SimpleNamespace

import litellm
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool

from app.dal import neo4j_dal, storage_dal, vector_dal
from app.features.rag import document_processor, rag_query
from app.features.workflow import agent_tester
from app.graph.nodes import document_ingestion_node, rag_node
from app.utils import image_upload
from tests.features.approvals.agent_kit import call

WORDS = "purple-elephant"


async def fails(*args, **kwargs):
    raise ValueError(WORDS)


def fails_at_once(*args, **kwargs):
    raise ValueError(WORDS)


@pytest.fixture
def said(caplog):
    caplog.set_level(logging.DEBUG)

    def lines() -> str:
        """The lines of the app, with the tracebacks."""
        formatter = logging.Formatter()
        return "\n".join(formatter.format(r) for r in caplog.records if r.name.startswith("app."))

    return lines


async def test_of_a_run_of_an_agent(agents, team, said):
    """A question, a tool whose error quotes its arguments, something said without a text, and an answer."""
    async def create_note(text: str = "") -> str:
        """Write."""
        raise ValueError(text)

    team.tools = [StructuredTool.from_function(coroutine=create_note, name="create_note")]
    thought = [{"type": "reasoning", "reasoning": WORDS}]
    team.says(AIMessage(content=thought, tool_calls=[call("create_note", "c1", text=WORDS)]), f"It is a {WORDS}.")
    async with aclosing(agent_tester.run_standalone_agent_stream(
        "a-1", f"What is a {WORDS}?", thread_id="t-1", requester_user_id="ann",
    )) as events:
        told = "".join([event async for event in events])
    assert f"It is a {WORDS}." in told and WORDS in team.told()[-1]
    assert "create_note" in said() and "empty text" in said() and WORDS not in said()


@pytest.mark.parametrize("found", [True, False])
async def test_of_a_search(monkeypatch, fake_db, said, found):
    """With each of its parts. Once they all fail, with the question in the text of the error."""
    async def embed(*args, **kwargs):
        return [0.1]

    async def one(*args, **kwargs):
        return [{"id": "1", "chunk_text": WORDS, "similarity": 0.9, "metadata": {}}]

    monkeypatch.setattr(rag_query, "get_query_embedding", embed)
    monkeypatch.setattr(litellm, "acompletion", fails)
    monkeypatch.setattr(vector_dal, "similarity_search", one if found else fails)
    monkeypatch.setattr(vector_dal, "db_manager", SimpleNamespace(client=SimpleNamespace(rpc=fails_at_once)))
    monkeypatch.setattr(neo4j_dal, "get_driver", fails)
    fake_db.seed("rag_stores", {"id": "s-1", "name": "Books", "config": {
        "embedding_model": "ollama/e", "llm_model": "m", "retrieval": {
            "use_keyword_search": True, "use_multi_query": True, "multi_query_llm_model": "m",
            "use_reranking": True, "rerank_llm_model": "m",
        },
    }})
    node = await rag_node.create_rag_node({"rag_store_id": "s-1"})
    await node({"thread_id": "t", "messages": [HumanMessage(WORDS)]})
    if found:
        await rag_query.vector_only_search("s-1", WORDS, embedding_model="e")
    for line in ("querying store", "hybrid_search", "generate_query", "keyword_search", "query_subgraph"):
        assert line in said()
    assert ("rerank:" in said()) == found and WORDS not in said()


KINDS = ["application/pdf", "text/plain", "text/csv", "image/png", "application/octet-stream"]


@pytest.mark.parametrize("kind", [
    *KINDS, *document_processor._EXCEL_MIMES, *document_processor._PPTX_MIMES, *document_processor._DOCX_MIMES,
])
def test_of_a_document(monkeypatch, said, kind):
    monkeypatch.setattr("fitz.open", fails_at_once)
    document_processor.extract_text(b"x", f"{WORDS}.x", kind)
    assert said() and WORDS not in said()


@pytest.mark.parametrize("read", [True, False])
async def test_of_a_document_that_a_workflow_reads(monkeypatch, fake_db, said, read):
    async def embedded(chunks, *args, **kwargs):
        return len(chunks)

    async def content(path):
        return b"text"

    monkeypatch.setattr(document_ingestion_node, "embed_and_store_chunks", embedded)
    monkeypatch.setattr(storage_dal, "download_file", content if read else fails)
    node = await document_ingestion_node.create_document_ingestion_node({"embedding_model": "ollama/e"})
    path = f"people/ann/document/{'a' * 32}_{WORDS}.txt"
    text = f"[Attachment info: storage_path='{path}', filename='{WORDS}.txt', mime_type='text/plain']"
    await node({"thread_id": "t", "messages": [HumanMessage(text)], "requester_user_id": "ann"})
    assert ("indexed" if read else "could not retrieve") in said() and WORDS not in said()


async def test_of_a_picture(monkeypatch, tmp_path, said):
    async def stored(*args, **kwargs):
        return {"signed_url": "https://x", "path": f"people/ann/{WORDS}.png"}

    file = Path(tmp_path, f"{WORDS}.png")
    for content, upload in ((None, stored), (b"", stored), (b"x", fails), (b"x", stored)):
        if content is not None:
            file.write_bytes(content)
        monkeypatch.setattr(storage_dal, "upload_file", upload)
        await image_upload._upload_shared_file_to_storage(str(file), file.name)
    assert len(said().splitlines()) >= 4 and WORDS not in said()
