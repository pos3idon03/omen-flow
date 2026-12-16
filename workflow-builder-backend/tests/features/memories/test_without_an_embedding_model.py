"""Memories are found by an embedding model. Without one in the settings there are none, and nothing is asked or changed."""

import uuid

import pytest
from langchain_core.messages import AIMessage

from app.dal import memory_dal
from app.features.queue import worker
from app.features.queue.tasks import memory_consolidation_task
from app.features.rag import embedding_manager
from app.features.workflow import memory_extractor, memory_retriever

WORKFLOW, TOOL = "00000000-0000-0000-0000-0000000000f1", "00000000-0000-0000-0000-0000000000f2"
NOTE = "purple-elephant"
SAID = "No embedding model is chosen"
PATHS = [f"/workflows/{WORKFLOW}/memories", f"/tools/{TOOL}/memories"]


@pytest.fixture
def asked(fake_db, monkeypatch):
    """The embedding models that were asked, and "chat" for each time the primary model was."""
    asked = []

    async def embed(*, model, input, **kwargs):
        asked.append(model)
        return type("Answer", (), {"data": [{"embedding": [0.1], "index": i} for i, _ in enumerate(input)]})()

    class Model:
        async def ainvoke(self, messages):
            asked.append("chat")
            return AIMessage(f'[{{"memory_type": "lesson", "content": "{NOTE}"}}]')

    monkeypatch.setattr(embedding_manager, "aembedding", embed)
    for module in (memory_extractor, memory_consolidation_task):
        monkeypatch.setattr(module, "init_chat_llm_from_db", lambda *args: Model())
    return asked


@pytest.fixture
def choose(fake_db):
    def choose() -> None:
        config_id = str(uuid.uuid4())
        fake_db.seed("llm_configs", {
            "id": config_id, "vendor_name": "mistral", "name": "embed", "type": "embedding", "status": "production",
            "api_key": "", "base_url": None, "max_tokens": 10, "temperature": 0.0,
        })
        fake_db.seed("system_settings", {"id": "s", "primary_embedding_config_id": config_id})

    return choose


def warnings(caplog) -> list[str]:
    assert NOTE not in caplog.text
    return [record.getMessage() for record in caplog.records if record.levelname == "WARNING" and SAID in record.getMessage()]


async def extract() -> int:
    return await memory_extractor.extract_and_store_memories(WORKFLOW, "default", "t", [{"role": "human", "content": NOTE}], [])


async def test_a_run_goes_on_without_memories(asked, caplog):
    assert await memory_retriever.retrieve_relevant_memories(WORKFLOW, "default", NOTE, tool_ids=[TOOL]) == ""
    assert asked == [] and len(warnings(caplog)) == 1


async def test_what_a_person_pinned_needs_no_model(asked, fake_db):
    fake_db.seed("workflow_memories", {
        "id": str(uuid.uuid4()), "org_id": "default", "tool_id": TOOL, "memory_type": "lesson", "scope": "tool",
        "content": NOTE, "pinned": True,
    })
    assert NOTE in await memory_retriever.retrieve_relevant_memories(WORKFLOW, "default", "hi", tool_ids=[TOOL])
    assert asked == []


async def test_so_does_one_whose_tool_failed(asked, caplog):
    assert await memory_retriever.fetch_recovery_memories([TOOL], NOTE) == ""
    assert asked == [] and len(warnings(caplog)) == 1


async def test_nothing_is_made_of_a_run(asked, fake_db, caplog):
    assert await extract() == 0
    assert asked == [] and fake_db.rows("workflow_memories") == []
    assert len(warnings(caplog)) == 1


@pytest.mark.parametrize("task,owner", [
    (worker.run_memory_consolidation, WORKFLOW), (worker.run_tool_memory_consolidation, TOOL),
])
async def test_what_is_there_stays_as_it_is(asked, fake_db, caplog, monkeypatch, task, owner):
    many = [{"id": str(i), "memory_type": "lesson", "content": NOTE} for i in range(9)]

    async def stored(_):
        return many

    async def changed(*args):
        raise AssertionError("a memory was changed")

    for name in ("get_mergeable_memories", "get_mergeable_tool_memories"):
        monkeypatch.setattr(memory_dal, name, stored)
    for name in ("delete_merged_memories", "insert_memories", "update_memory"):
        monkeypatch.setattr(memory_dal, name, changed)
    assert await task({}, owner, "default") == {"status": "skipped", "reason": "no_embedding_model"}
    assert asked == [] and len(warnings(caplog)) == 1


@pytest.mark.parametrize("path", PATHS)
async def test_who_writes_one_is_told_what_to_do(client, as_role, asked, fake_db, path):
    as_role("Builder")
    row = {"id": "m1", "memory_type": "lesson", "content": "old", "pinned": False}
    fake_db.seed("workflow_memories", row)
    answers = [
        await client.post(path, json={"content": NOTE, "memory_type": "lesson"}),
        await client.patch(f"{path}/m1", json={"content": NOTE}),
    ]
    for answer in answers:
        assert answer.status_code == 422 and SAID in answer.json()["detail"] and "Settings" in answer.json()["detail"]
    [kept] = fake_db.rows("workflow_memories")
    assert kept["content"] == "old" and asked == []
    assert (await client.patch(f"{path}/m1", json={"pinned": True})).json()["pinned"], "that needs no model"


async def test_the_chosen_one_is_asked(asked, choose, fake_db, client, as_role, monkeypatch):
    async def latest(*args, **kwargs):
        return fake_db.rows("workflow_memories")[-1:]

    monkeypatch.setattr(memory_dal, "list_memories", latest)
    as_role("Builder")
    choose()
    assert await extract() == 1
    assert asked == ["chat", "mistral/embed"]
    await memory_retriever.retrieve_relevant_memories(WORKFLOW, "default", NOTE, tool_ids=[TOOL])
    assert asked[2:] == ["mistral/embed"], "once for both kinds"
    assert (await client.post(PATHS[0], json={"content": NOTE, "memory_type": "lesson"})).status_code == 201
