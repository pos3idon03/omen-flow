"""Many memories become a few. Whatever goes wrong on the way, what was known before is still known."""

import uuid

import pytest
from langchain_core.messages import AIMessage

from app.dal import memory_dal
from app.features.queue import worker
from app.features.queue.tasks import memory_consolidation_task
from app.features.rag import embedding_manager
from app.features.workflow import memory_extractor
from tests.fakes import FakeQuery

WORKFLOW, TOOL = "00000000-0000-0000-0000-0000000000f1", "00000000-0000-0000-0000-0000000000f2"
TABLE = "workflow_memories"
OLD, MERGED = [f"old {i}" for i in range(5)], ["merged a", "merged b"]
BOTH_JOBS = pytest.mark.parametrize("task,owner", [
    (worker.run_memory_consolidation, WORKFLOW), (worker.run_tool_memory_consolidation, TOOL),
])


@pytest.fixture
def model(fake_db, monkeypatch):
    """The primary model, which makes ``MERGED`` of everything. ``read`` is what it was given, ``meanwhile`` runs as it thinks."""
    config_id = str(uuid.uuid4())
    fake_db.seed("llm_configs", {
        "id": config_id, "vendor_name": "mistral", "name": "embed", "type": "embedding", "status": "production",
        "api_key": "", "base_url": None, "max_tokens": 10, "temperature": 0.0,
    })
    fake_db.seed("system_settings", {"id": "s", "primary_embedding_config_id": config_id})

    class Model:
        read: list[str] = []
        meanwhile = None

        async def ainvoke(self, messages):
            self.read = [*self.read, messages[-1].content]
            if self.meanwhile:
                await self.meanwhile()
            return AIMessage('[{"content": "merged a"}, {"content": "merged b"}]')

    class Extractor:
        async def ainvoke(self, messages):
            return AIMessage(f'[{{"memory_type": "lesson", "content": "new", "tool_ids": ["{TOOL}"]}}]')

    async def embed(*, model, input, **kwargs):
        return type("Answer", (), {"data": [{"embedding": [0.1], "index": i} for i, _ in enumerate(input)]})()

    model = Model()
    monkeypatch.setattr(embedding_manager, "aembedding", embed)
    monkeypatch.setattr(memory_consolidation_task, "init_chat_llm_from_db", lambda *args: model)
    monkeypatch.setattr(memory_extractor, "init_chat_llm_from_db", lambda *args: Extractor())
    return model


def remember(fake_db, *contents: str, **fields) -> None:
    fake_db.seed(TABLE, *({
        "org_id": "default", "workflow_id": WORKFLOW, "tool_id": TOOL, "memory_type": "lesson", "scope": "tool",
        "content": content, "pinned": False, "source": "auto", **fields,
    } for content in contents))


async def a_run_ends() -> None:
    """The run of a workflow that used the tool, of which one memory is made."""
    await memory_extractor.extract_and_store_memories(
        WORKFLOW, "default", "t", [{"role": "human", "content": "hi"}], [], tool_map={TOOL: "search"},
    )


def known(fake_db) -> list[str]:
    return sorted(row["content"] for row in fake_db.rows(TABLE))


@BOTH_JOBS
async def test_the_merged_ones_take_the_place_of_the_old(model, fake_db, task, owner):
    remember(fake_db, *OLD)
    assert await task({}, owner, "default") == {"status": "completed", "deleted": 5, "inserted": 2}
    assert known(fake_db) == MERGED


@BOTH_JOBS
async def test_when_the_new_ones_cannot_be_stored_the_old_stay(model, fake_db, monkeypatch, caplog, task, owner):
    async def broken(rows):
        raise ConnectionError(f"lost: {rows[0]['content']}")

    remember(fake_db, *OLD)
    monkeypatch.setattr(memory_dal, "insert_memories", broken)
    assert (await task({}, owner, "default"))["status"] == "error"
    assert known(fake_db) == OLD
    assert MERGED[0] not in caplog.text and OLD[0] not in caplog.text


@BOTH_JOBS
async def test_when_only_some_are_stored_the_old_stay(model, fake_db, monkeypatch, task, owner):
    store = memory_dal.insert_memories

    async def only_the_first(rows):
        return await store(rows[:1])

    remember(fake_db, *OLD)
    monkeypatch.setattr(memory_dal, "insert_memories", only_the_first)
    assert await task({}, owner, "default") == {"status": "completed", "deleted": 0, "inserted": 1}
    assert known(fake_db) == ["merged a", *OLD]


@BOTH_JOBS
async def test_when_the_old_cannot_be_deleted_the_next_time_merges_both(model, fake_db, monkeypatch, task, owner):
    async def broken(ids):
        raise ConnectionError("lost")

    remember(fake_db, *OLD)
    with monkeypatch.context() as broke:
        broke.setattr(memory_dal, "delete_merged_memories", broken)
        await task({}, owner, "default")
    assert known(fake_db) == MERGED + OLD
    await task({}, owner, "default")
    assert known(fake_db) == MERGED
    assert all(content in model.read[-1] for content in MERGED + OLD)


@BOTH_JOBS
async def test_however_many_the_old_ones_are_deleted(model, fake_db, monkeypatch, task, owner):
    """Their ids are in the address of the request, which has a limit."""
    find = FakeQuery.in_

    def in_(query, column, values):
        if sum(map(len, values)) > 8000:
            raise ConnectionError("URI too long")
        return find(query, column, values)

    remember(fake_db, *(f"old {i}" for i in range(250)))
    monkeypatch.setattr(FakeQuery, "in_", in_)
    assert await task({}, owner, "default") == {"status": "completed", "deleted": 250, "inserted": 2}
    assert known(fake_db) == MERGED


@BOTH_JOBS
async def test_what_a_person_pinned_or_wrote_stays_as_it_is(model, fake_db, task, owner):
    remember(fake_db, *OLD)
    remember(fake_db, "pinned", pinned=True)
    remember(fake_db, "written", source="human")
    theirs = [dict(row) for row in fake_db.rows(TABLE)[-2:]]
    await task({}, owner, "default")
    assert known(fake_db) == [*MERGED, "pinned", "written"]
    assert [row for row in fake_db.rows(TABLE) if row["content"] in ("pinned", "written")] == theirs
    [read] = model.read
    assert "pinned" not in read and "written" not in read


@BOTH_JOBS
@pytest.mark.parametrize("change", [{"pinned": True}, {"source": "human", "content": "old 0, put right"}])
async def test_so_does_one_that_a_person_changes_meanwhile(model, fake_db, task, owner, change):
    async def a_person_changes_it():
        await memory_dal.update_memory(fake_db.rows(TABLE)[0]["id"], change)

    remember(fake_db, *OLD)
    model.meanwhile = a_person_changes_it
    await task({}, owner, "default")
    assert known(fake_db) == [*MERGED, change.get("content", "old 0")]


@pytest.mark.parametrize("theirs", [{"pinned": True}, {"source": "human"}])
async def test_a_run_starts_no_merging_for_those_of_a_person(model, fake_db, fake_redis, theirs):
    remember(fake_db, *(f"theirs {i}" for i in range(60)), **theirs)
    await a_run_ends()
    assert fake_redis.jobs == []


async def test_a_run_starts_it_once_for_many_others(model, fake_db, fake_redis):
    remember(fake_db, *(f"old {i}" for i in range(60)))
    await a_run_ends()
    await a_run_ends()
    assert [(job.name, job.args[0]) for job in fake_redis.jobs] == [
        ("run_memory_consolidation", WORKFLOW), ("run_tool_memory_consolidation", TOOL),
    ]


@pytest.mark.parametrize("other,owner", [
    (worker.run_memory_consolidation, WORKFLOW), (worker.run_tool_memory_consolidation, TOOL),
])
async def test_two_at_once_lose_none(model, fake_db, other, owner):
    """A tool's memories are reached by the job of the workflow and by that of the tool."""
    async def the_other_one_runs():
        model.meanwhile = None
        await other({}, owner, "default")

    remember(fake_db, *OLD)
    model.meanwhile = the_other_one_runs
    await worker.run_memory_consolidation({}, WORKFLOW, "default")
    assert set(known(fake_db)) == set(MERGED)
