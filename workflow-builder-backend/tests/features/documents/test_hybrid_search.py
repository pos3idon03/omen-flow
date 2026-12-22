"""A search of a knowledge base by meaning and by words: what is asked of the database, and what the model gets to read."""

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.dal import vector_dal
from app.features.rag import rag_query, reranker
from app.features.tools.knowledge_store_tool import create_knowledge_store_query_tool
from app.graph.nodes import rag_node
from app.models.rag import ChunkingConfig

WHOLE = "x" * (ChunkingConfig().chunk_size - 7) + "invoice"  # a chunk of the default size, with the word at its end


def chunk(name: str, text: str = "") -> dict:
    return {"id": name, "chunk_text": text or f"text of {name}", "metadata": {}}


@pytest.fixture
def database(monkeypatch):
    """What each function of the database finds. ``asked`` has every call."""
    found, asked = {"match_rag_embeddings": [], "keyword_search_rag_embeddings": []}, []

    def rpc(name, params):
        asked.append((name, params))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=found[name]))

    async def embed(query, **kwargs):
        return [0.1]

    monkeypatch.setattr(vector_dal, "db_manager", SimpleNamespace(client=SimpleNamespace(rpc=rpc)))
    monkeypatch.setattr(rag_query, "get_query_embedding", embed)
    return SimpleNamespace(
        by_meaning=found["match_rag_embeddings"], by_words=found["keyword_search_rag_embeddings"], asked=asked,
    )


async def search(**options) -> dict:
    return await rag_query.hybrid_search(
        "s-1", "invoice", use_graph=False, use_keyword=True, embedding_model="e", **options,
    )


async def test_a_chunk_that_both_searches_find_comes_first_and_once(database):
    database.by_meaning += [chunk("near"), chunk("shared")]
    database.by_words += [chunk("shared"), chunk("word")]
    result = await search()
    assert [found["id"] for found in result["fused_results"]] == ["shared", "near", "word"]
    text = result["context_text"]
    assert text.count("text of shared") == 1 and text.index("text of shared") < text.index("text of near")


async def test_the_search_by_words_calls_its_function_with_these_names(database):
    """tests/migrations/run_093.sh sends the same body to a real database, copied by hand."""
    await search(use_vector=False, top_k=4)
    assert database.asked == [
        ("keyword_search_rag_embeddings", {"query_text": "invoice", "match_count": 4, "filter_store_id": "s-1"}),
    ]


async def test_the_models_get_a_whole_chunk_and_a_part_of_a_huge_one(database, monkeypatch):
    read = []

    async def ainvoke(messages):
        read.append(messages[-1].content)
        return AIMessage('[{"index": 0, "score": 9}, {"index": 1, "score": 1}]')

    async def connection(model):
        return {}

    monkeypatch.setattr(reranker, "resolve_model_connection", connection)
    monkeypatch.setattr(reranker, "init_chat_llm", lambda config: SimpleNamespace(ainvoke=ainvoke))
    database.by_words += [chunk("whole", WHOLE), chunk("huge", "y" * 50_000)]
    result = await search(use_reranking=True, rerank_llm_model="m")
    for given in (*read, result["context_text"]):
        assert WHOLE in given and 1_000 <= given.count("y") <= 2_100
    assert len(read) == 1


@pytest.mark.parametrize("asked_for,used", [(1, 3), (5, 5), (1_000_000, 50)])
async def test_an_agent_gets_no_more_chunks_than_a_person_may_ask_for(database, asked_for, used):
    tool = create_knowledge_store_query_tool({
        "rag_store_id": "s-1", "database": "neo4j", "use_graph": False, "use_vector": False, "use_keyword": True,
        "embedding_model": "e",
    })
    await tool.ainvoke({"query": "a" * 9_000 + "the end", "top_k": asked_for})
    [(_, params)] = database.asked
    assert params["match_count"] == used
    assert len(params["query_text"]) < 8_100 and params["query_text"].endswith("the end")


async def test_a_step_searches_with_both_ends_of_a_long_request(database, fake_db):
    fake_db.seed("rag_stores", {"id": "s-1", "name": "Books", "config": {
        "embedding_model": "ollama/e", "llm_model": "m", "retrieval": {"use_keyword_search": True},
    }})
    database.by_words.append(chunk("word"))
    node = await rag_node.create_rag_node({"rag_store_id": "s-1", "use_graph": False, "use_vector": False})
    result = await node({"messages": [HumanMessage("Notice period? " + "a" * 90_000 + " thanks")]})
    [(_, params)] = database.asked
    assert len(params["query_text"]) < 8_100
    assert params["query_text"].startswith("Notice period?") and params["query_text"].endswith("thanks")
    assert "text of word" in result["messages"][0].content


@pytest.mark.parametrize("length,status", [(8_000, 200), (8_001, 422)])
async def test_a_question_of_the_api_has_a_limit(client, database, fake_db, length, status):
    store = "5b0c4ad6-6f0e-4f43-9a63-0a3a3ad2a001"
    fake_db.seed("rag_stores", {
        "id": store, "name": "Books", "mode": "vector", "config": {"embedding_model": "ollama/e", "llm_model": "m"},
    })
    answer = await client.post(f"/rag/{store}/query", json={"query": "a" * length})
    assert answer.status_code == status, answer.text
