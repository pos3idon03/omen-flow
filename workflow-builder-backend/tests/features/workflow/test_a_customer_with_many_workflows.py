"""With 1,000 workflows every list still works: the ids that a request asks for stand in its address (see ``FakeQuery.in_``)."""

import random
import uuid

import pytest

from app.dal import chat_dal, workflow_dal
from app.features.workflow.workflows_liaison_internal import CHAT_CHANNEL, fetch_candidate_workflows

IDS = [str(uuid.UUID(int=n)) for n in range(1, 1001)]
POSITION = str(uuid.UUID(int=5000))
NAMES = [f"Workflow {n:04d}" for n in range(1, 1001)]


@pytest.fixture
def many(fake_db, as_role):
    as_role("Admin", "ann")
    rows = [{"id": i, "name": name, "description": "d"} for i, name in zip(IDS, NAMES, strict=True)]
    random.Random(1).shuffle(rows)
    fake_db.seed("workflows", *rows)
    fake_db.seed("nodes", *(
        {"workflow_id": i, "node_type": "trigger", "config": {"trigger_service": service}}
        for i in IDS for service in ("slack", "chat")
    ))
    fake_db.seed("workflow_schedules", *({"workflow_id": i, "cron_expression": "0 9 * * *", "is_active": True} for i in IDS))
    fake_db.seed("job_positions", {"id": POSITION, "name": "All"})
    fake_db.seed("job_position_workflows", *({"job_position_id": POSITION, "workflow_id": i} for i in IDS))
    fake_db.seed("standalone_agents", *({"id": i, "name": name, "description": "d"} for i, name in zip(IDS, NAMES, strict=True)))
    fake_db.seed("job_position_agents", *({"job_position_id": POSITION, "agent_id": i} for i in IDS))
    return fake_db


async def test_each_one_can_be_found_for_a_message_in_the_same_order(many):
    assert [w["name"] for w in await fetch_candidate_workflows(CHAT_CHANNEL, None)] == NAMES
    assert [w["name"] for w in await fetch_candidate_workflows(CHAT_CHANNEL, set(IDS[:300]))] == NAMES[:300]


@pytest.mark.parametrize("path", ["/chat/workflows", "/chat/workflows?job_position_id=" + POSITION])
async def test_the_chat_lists_them(many, client, path):
    response = await client.get(path)
    assert response.status_code == 200 and [w["name"] for w in response.json()] == NAMES


async def test_the_builder_lists_them_with_their_triggers_and_schedules(many, client, monkeypatch):
    async def all_of_them(**_):
        return [{**row, "nodes": [{"count": 2}], "edges": [{"count": 1}], "created_at": "2026-01-01T00:00:00+00:00"}
                for row in many.rows("workflows")]

    monkeypatch.setattr(workflow_dal, "list_workflows", all_of_them)
    response = await client.get("/workflows")
    assert response.status_code == 200, response.text
    assert len(response.json()) == 1000
    assert all(len(w["triggers"]) == 2 and w["schedule_config"] for w in response.json())


async def test_a_job_position_has_them_and_as_many_agents(many, client):
    for path in ("/job-positions", f"/job-positions/{POSITION}"):
        response = await client.get(path)
        assert response.status_code == 200, response.text
        found = response.json()
        found = found.get("job_positions", [found])[0]
        assert (len(found["workflows"]), len(found["agents"])) == (1000, 1000)


async def test_the_unfinished_messages_of_many_conversations(many):
    many.seed("chat_messages", *({"chat_id": i, "message_type": "pending", "metadata": {}} for i in IDS[:200]))
    assert len(await chat_dal.list_unfinished(IDS[:200])) == 200
    assert await chat_dal.get_conversations(IDS[:200], "ann") == []
