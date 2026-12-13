"""Documents of a knowledge base: what may be uploaded, and that reading them in always ends and can be tried again."""

import pytest

from app.dal import storage_dal, vector_dal
from app.features.queue import backpressure
from app.features.queue.tasks import rag_extraction_task
from app.features.rag import document_processor

STORE = "00000000-0000-0000-0000-0000000000b1"
OTHER = "00000000-0000-0000-0000-0000000000b2"
CONFIG = {"embedding_model": "openai/embed", "extraction_llm_model": "openai/gpt"}
MB = 1024 * 1024


@pytest.fixture(autouse=True)
def stores(fake_db, fake_redis, monkeypatch):
    """Two vector stores, and a storage that keeps its files in ``stored``."""
    for store_id in (STORE, OTHER):
        fake_db.seed("rag_stores", {
            "id": store_id, "name": store_id[-2:], "description": "", "mode": "vector", "status": "draft", "config": dict(CONFIG),
            "document_count": 0, "triple_count": 0, "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        })
    stored: dict[str, bytes] = {}

    async def upload(file_bytes, filename, content_type, folder=""):
        stored[f"{folder}/{filename}"] = file_bytes
        return {"path": f"{folder}/{filename}", "signed_url": "https://storage.example/x"}

    async def delete(path):
        stored.pop(path, None)

    async def nothing(*args, **kwargs):
        return None

    async def download(path):
        return stored.get(path)

    async def embed(chunks, *args, **kwargs):
        return len(chunks)

    monkeypatch.setattr(storage_dal, "upload_file", upload)
    monkeypatch.setattr(storage_dal, "delete_file", delete)
    monkeypatch.setattr(vector_dal, "delete_embeddings_for_document", nothing)
    monkeypatch.setattr(rag_extraction_task, "_download_document", download)
    monkeypatch.setattr(rag_extraction_task, "embed_and_store_chunks", embed)
    return stored


@pytest.fixture
def upload(client):
    async def send(content: bytes = b"a,b", name: str = "a.csv", kind: str = "text/csv", store: str = STORE):
        return await client.post(f"/rag/{store}/documents", files={"file": (name, content, kind)})

    return send


@pytest.fixture
def status(fake_db):
    return lambda: fake_db.rows("rag_stores")[0]["status"]


# -- uploading -------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("size,expected", [(0, 200), (1, 200), (50 * MB - 1, 200), (50 * MB, 200), (50 * MB + 1, 400)])
async def test_the_largest_file(upload, stores, size, expected):
    assert (await upload(b"x" * size)).status_code == expected and len(stores) == (expected == 200)


@pytest.mark.parametrize("kind", ["application/x-msdownload", "text/html", "application/zip", "image/svg+xml", ""])
async def test_other_kinds_are_refused(upload, stores, fake_db, kind):
    assert (await upload(kind=kind)).status_code == 400
    assert stores == {} and fake_db.rows("rag_documents") == []


async def test_a_store_that_is_gone_gets_no_file(upload, stores):
    assert (await upload(store="00000000-0000-0000-0000-0000000000ff")).status_code == 400 and stores == {}


async def test_a_document_is_deleted_only_through_its_own_store(upload, client, stores, fake_db):
    document = (await upload()).json()["id"]
    assert (await client.delete(f"/rag/{OTHER}/documents/{document}")).status_code == 404
    assert len(stores) == len(fake_db.rows("rag_documents")) == 1
    assert (await client.delete(f"/rag/{STORE}/documents/{document}")).status_code == 204
    assert stores == {} and fake_db.rows("rag_documents") == []
    assert (await client.delete(f"/rag/{STORE}/documents/{document}")).status_code == 404


# -- reading in -------------------------------------------------------------------------------------------------------------------------

async def test_it_is_read_in_once_at_a_time(client, fake_redis, status):
    assert (await client.post(f"/rag/{STORE}/extract")).json()["status"] == "started"
    assert (await client.post(f"/rag/{STORE}/extract")).json()["status"] == "already_running"
    assert len(fake_redis.jobs) == 1 and status() == "processing"


@pytest.mark.parametrize("fault", ["overloaded", "queue down"])
async def test_when_it_could_not_be_queued_it_can_be_tried_again(client, fake_redis, status, monkeypatch, fault):
    with monkeypatch.context() as patch:
        async def overloaded():
            return True

        async def down(*args, **kwargs):
            raise ConnectionError("redis")

        if fault == "overloaded":
            patch.setattr(backpressure, "is_overloaded", overloaded)
        else:
            patch.setattr(fake_redis.arq_pool, "enqueue_job", down)
        assert (await client.post(f"/rag/{STORE}/extract")).status_code >= 400
    assert status() != "processing"
    assert (await client.post(f"/rag/{STORE}/extract")).json()["status"] == "started"


async def test_none_one_and_a_broken_document(upload, stores, fake_db, status):
    """One that cannot be fetched is marked, and the others are read."""
    assert (await rag_extraction_task.run_rag_extraction({}, STORE))["documents"] == 0 and status() == "ready"
    await upload(b"Name,City\nAnn,\xce\x91\xce\xb8\xce\xae\xce\xbd\xce\xb1\x00", "one.csv")
    await upload(b"x,y", "gone.csv")
    stores.pop(f"rag/{STORE}/gone.csv")
    assert (await rag_extraction_task.run_rag_extraction({}, STORE))["documents"] == 1 and status() == "ready"
    assert {d["filename"]: d["status"] for d in fake_db.rows("rag_documents")} == {"one.csv": "indexed", "gone.csv": "error"}


async def test_a_fault_ends_it_and_it_can_be_tried_again(upload, client, status, monkeypatch):
    await upload()
    asked = []

    async def down(*args, **kwargs):
        asked.append(1)
        raise ConnectionError("model")

    monkeypatch.setattr(rag_extraction_task, "embed_and_store_chunks", down)
    await rag_extraction_task.run_rag_extraction({}, STORE)
    assert asked and status() == "error"
    assert (await client.post(f"/rag/{STORE}/extract")).json()["status"] == "started"


@pytest.mark.parametrize("chunking", [
    {"chunk_size": 0}, {"chunk_size": -5}, {"chunk_overlap": -1}, {"chunk_size": "many"}, {"chunk_size": None},
], ids=repr)
async def test_parts_of_no_size_are_not_saved(client, fake_db, chunking):
    body = {"name": "New", "config": {"chunking": chunking}}
    assert (await client.post("/rag", json=body)).status_code == 422
    assert (await client.put(f"/rag/{STORE}", json=body)).status_code == 422
    assert len(fake_db.rows("rag_stores")) == 2 and fake_db.rows("rag_stores")[0]["config"] == CONFIG


@pytest.mark.parametrize("size,overlap", [(10, 0), (10, 8), (10, 9), (10, 10), (10, 11), (1, 0), (1, 1), (1000, 999)])
@pytest.mark.parametrize("strategy", ["fixed", "semantic", "section", "unknown"])
def test_cutting_into_parts_always_ends(size, overlap, strategy):
    """Every part costs one look at the text, so counting them finds a loop without waiting for it."""
    class Counted(str):
        looks = 0

        def __getitem__(self, key):
            Counted.looks += 1
            assert Counted.looks < 5000, "it goes round in circles"
            return str.__getitem__(self, key)

    text = Counted("aaaaaaaa bbbbbbb. Cccc ddd\n\n# Eeee\nffff " * 20)
    parts = document_processor.chunk_text(text, strategy=strategy, chunk_size=size, chunk_overlap=overlap)
    assert parts and [p["index"] for p in parts] == list(range(len(parts)))
    found = "".join(p["text"] for p in parts)
    assert {"aaaaaaaa"[:size], "Cccc"[:size]} <= {found[i:i + n] for n in (1, 4, 8) for i in range(len(found))}
