"""A knowledge base that was made from a conversation is only for those who may read the conversation."""

import pytest
from fastapi.routing import iter_route_contexts

from app.features.rag import rag_manager
from app.main import app


SHARED, ANNS, LOOSE = (f"00000000-0000-0000-0000-0000000000{n}" for n in ("c1", "c2", "c3"))
DOCUMENT = "00000000-0000-0000-0000-0000000000d1"
SECRET = "eyJhbGciOi-secret"


@pytest.fixture(autouse=True)
def stores(fake_db, fake_redis):
    for store_id, config in ((SHARED, {}), (ANNS, {"thread_id": "t-1", "run_id": "r-1"}), (LOOSE, {"thread_id": "", "ephemeral": True})):
        fake_db.seed("rag_stores", {
            "id": store_id, "name": store_id[-2:], "description": "", "mode": "vector", "status": "ready", "config": config,
            "document_count": 1, "triple_count": 0, "created_at": "2026-01-01T00:00:00+00:00",
        })
        fake_db.seed("rag_documents", {
            "id": DOCUMENT, "rag_store_id": store_id, "filename": "a.pdf", "storage_path": f"rag/{store_id}/a.pdf",
            "created_at": "2026-01-01T00:00:00+00:00",
        })
    fake_db.seed("conversation_owners", {"thread_id": "t-1", "user_id": "ann"})


ROUTES = sorted(
    (method, route.path) for route in iter_route_contexts(app.routes)
    if route.path.startswith("/rag/{store_id}") for method in route.methods
)


def test_there_are_such_routes():
    assert len(ROUTES) >= 18


@pytest.mark.parametrize("method,path", ROUTES)
async def test_every_route_is_closed_to_others(client, as_role, fake_db, method, path):
    as_role("Builder", "ben")
    before = [dict(row) for row in fake_db.rows("rag_stores")]
    for store in (ANNS, LOOSE, "00000000-0000-0000-0000-0000000000ff"):
        url = path.replace("{store_id}", store).replace("{", "").replace("}", "")
        files = {"file": ("a.csv", b"a,b", "text/csv")} if path.endswith("/documents") else None
        response = await client.request(method, url, **({"files": files} if files else {"json": {}} if method != "GET" else {}))
        assert (response.status_code, response.json()) == (404, {"detail": "RAG store not found"})
    assert fake_db.rows("rag_stores") == before


@pytest.mark.parametrize("who,role,seen", [
    ("ann", "Viewer", {SHARED, ANNS}), ("ben", "Builder", {SHARED}), ("eve", "Admin", {SHARED, ANNS, LOOSE}),
])
async def test_the_list_and_the_store_itself(client, as_role, who, role, seen):
    as_role(role, who)
    listed = (await client.get("/rag", params={"include_thread_scoped": True})).json()
    assert {row["id"] for row in listed} == seen
    for store in (SHARED, ANNS, LOOSE):
        response = await client.get(f"/rag/{store}")
        assert (response.status_code == 200) == (store in seen)
        assert "storage_path" not in response.text and f"rag/{store}" not in response.text


async def test_a_request_does_not_move_a_store_to_another_conversation(client, as_role, fake_db):
    as_role("Builder", "ann")
    for store in (ANNS, SHARED):
        assert (await client.put(f"/rag/{store}", json={"config": {"thread_id": "t-9", "embedding_model": "m"}})).status_code == 200
    configs = {row["id"]: row["config"] for row in fake_db.rows("rag_stores")}
    assert configs[ANNS] == {"embedding_model": "m", "thread_id": "t-1", "run_id": "r-1"}
    assert configs[SHARED] == {"embedding_model": "m"}


async def test_a_question_is_changed_only_through_its_own_store(client, as_role, fake_db):
    fake_db.seed("rag_ground_truth_questions", {"id": "q-1", "rag_store_id": ANNS, "question": "x", "created_at": "2026-01-01"})
    as_role("Builder", "ben")
    assert (await client.patch(f"/rag/{SHARED}/ground-truth/q-1", json={"question": "y"})).status_code == 404
    assert (await client.delete(f"/rag/{SHARED}/ground-truth/q-1")).status_code == 404
    assert [r["question"] for r in fake_db.rows("rag_ground_truth_questions")] == ["x"]


@pytest.mark.parametrize("method,path,broken", [
    ("POST", "/rag", "create_store"), ("POST", f"/rag/{SHARED}/documents", "upload_document"),
    ("POST", f"/rag/{SHARED}/extract", "trigger_extraction"), ("POST", f"/rag/{SHARED}/extract/cancel", "cancel_extraction"),
])
async def test_the_text_of_an_error_is_not_told(client, monkeypatch, caplog, method, path, broken):
    async def fails(*args, **kwargs):
        raise ConnectionError(SECRET)

    monkeypatch.setattr(rag_manager, broken, fails)
    sent = {"files": {"file": ("a.csv", b"a", "text/csv")}} if path.endswith("documents") else {"json": {"name": "x"}}
    response = await client.request(method, path, **sent)
    assert response.status_code == 500 and SECRET not in response.text + caplog.text


async def test_nor_that_of_an_evaluation(client, monkeypatch, caplog):
    async def fails(*args, **kwargs):
        raise ConnectionError(SECRET)

    monkeypatch.setattr("app.routes.rag.evaluate_rag", fails)
    monkeypatch.setattr("app.routes.rag.resolve_rag_embedding_model", lambda cfg: _same("m"))
    monkeypatch.setattr("app.features.rag.synthetic_eval_data.generate_synthetic_questions", fails)
    for path, body in (("evaluate", {"questions": [{"question": "a", "expected_answer": "b"}]}), ("ground-truth/generate", {})):
        response = await client.post(f"/rag/{SHARED}/{path}", json=body)
        assert response.status_code == 500, response.text
        assert SECRET not in response.text + caplog.text


async def _same(value):
    return value
