"""A name that exists already, and a value that is none of the known ones, are refused with a sentence."""

import uuid

import pytest
from postgrest.exceptions import APIError

from app.dal import department_dal

PRICE = {"vendor_name": "openai", "input_cost_per_million_tokens": 1, "output_cost_per_million_tokens": 2}
CREATE = [
    ("/operational-roles", {"name": "Finance"}),
    ("/job-positions", {"name": "Finance"}),
    ("/departments", {"name": "Finance"}),
    ("/llm/vendors", {**PRICE, "model_name": "gpt"}),
]


def says_so_without_internals(response) -> None:
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]
    for internal in ("duplicate key", "constraint", "_key", "operational_", "job_position", "departments", "llm_vendors"):
        assert internal not in response.text


@pytest.mark.parametrize("path,body", CREATE)
async def test_the_same_name_twice_is_refused(client, fake_db, path, body):
    assert (await client.post(path, json=body)).status_code == 201
    before = repr(fake_db.tables)
    says_so_without_internals(await client.post(path, json=body))
    assert repr(fake_db.tables) == before


@pytest.mark.parametrize("path,body", CREATE)
async def test_a_name_cannot_be_changed_to_one_that_exists(client, fake_db, path, body):
    other = {**body, ("model_name" if "model_name" in body else "name"): "Other"}
    await client.post(path, json=body)
    second = (await client.post(path, json=other)).json()
    before = repr(fake_db.tables)
    says_so_without_internals(await client.put(f"{path}/{second['id']}", json=body))
    assert repr(fake_db.tables) == before


async def test_an_agent_is_granted_once(client, fake_db):
    grant = {"user_id": str(uuid.UUID(int=1)), "agent_id": str(uuid.UUID(int=2)), "username": "u"}
    assert (await client.post("/agent-access", json=grant)).status_code == 201
    says_so_without_internals(await client.post("/agent-access", json=grant))
    assert len(fake_db.rows("agent_access")) == 1


@pytest.mark.parametrize("code", ["23503", "57014", None])
async def test_other_errors_of_the_database_are_no_conflict(client, fake_db, monkeypatch, code):
    async def broken():
        raise APIError({"message": "boom", "code": code, "hint": None, "details": None})

    monkeypatch.setattr(department_dal, "list_departments", broken)
    with pytest.raises(APIError):  # the server answers 500
        await client.get("/departments")


@pytest.mark.parametrize("field,value", [
    ("mode", "planner"), ("mode", ""), ("mode", "Manual"), ("mode", None),
    ("conversation_type", "deep_agent"), ("conversation_type", ""),
])
async def test_an_unknown_kind_of_conversation_is_refused(client, fake_db, field, value):
    response = await client.post("/chat/conversations", json={"mode": "manual", field: value})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
    assert fake_db.rows("chat_conversations") == []


async def test_a_conversation_cannot_be_changed_to_an_unknown_kind(client, fake_db):
    made = (await client.post("/chat/conversations", json={"mode": "auto", "conversation_type": "agent"})).json()
    response = await client.patch(f"/chat/conversations/{made['id']}", json={"conversation_type": "deep_agent"})
    assert response.status_code == 422
    assert fake_db.rows("chat_conversations")[0]["conversation_type"] == "agent"


@pytest.mark.parametrize("mode", ["manual", "auto"])
@pytest.mark.parametrize("kind", [None, "workflow", "agent", "free_planning"])
async def test_the_known_kinds_are_accepted(client, fake_db, mode, kind):
    response = await client.post("/chat/conversations", json={"mode": mode, "conversation_type": kind})
    assert response.status_code == 201
