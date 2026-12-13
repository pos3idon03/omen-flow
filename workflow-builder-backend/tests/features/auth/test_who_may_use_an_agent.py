"""Without a grant (``agent_access``) nobody below a builder runs an agent, whoever planned it."""

import pytest

from app.features.agents.deep_agent_orchestrator import _build_agents_catalogue
from tests.features.auth.test_conversation_owners import AGENT, CONV, ON_PLAN, PLAN, RESUME_PLAN, began, own  # noqa: F401

HIDDEN = "00000000-0000-0000-0000-0000000000a2"
TWO_STEPS = {"plan": {"steps": [PLAN["steps"][0], {**PLAN["steps"][0], "step_number": 2, "agent_id": HIDDEN}]}}
CHAT = [
    (f"/agents/{HIDDEN}/chat/stream", {"message": "hi", "thread_id": "t-1"}),
    (f"/agents/{HIDDEN}/chat/t-1/resume", {"decision": "approved"}),
]
PLANS = [
    ("/deep-agent/execute/stream", {**ON_PLAN, **TWO_STEPS}),
    ("/deep-agent/execute/resume/stream", {**RESUME_PLAN, **TWO_STEPS}),
    ("/deep-agent/runs/start", {**ON_PLAN, **TWO_STEPS}),
    ("/deep-agent/runs/resume", {**RESUME_PLAN, **TWO_STEPS}),
]


@pytest.fixture
def ann(fake_db, began, as_role):  # noqa: F811
    """She may use one of the two agents."""
    fake_db.seed("standalone_agents", {"id": HIDDEN, "name": "Payroll", "config": {}})
    fake_db.seed("agent_access", {"user_id": "ann", "agent_id": AGENT})
    fake_db.seed("deep_agent_conversations", {"id": CONV, "user_id": "ann"})
    own(fake_db, "t-1", "ann")
    as_role("Viewer", "ann")


@pytest.mark.parametrize("path,body", CHAT + PLANS)
async def test_an_agent_without_a_grant_does_not_start(client, ann, began, fake_redis, path, body):  # noqa: F811
    response = await client.post(path, json=body)
    assert response.status_code == 403 and response.json() == {"detail": "Not allowed to use this agent", "code": "agent_not_allowed"}
    assert began == [] and fake_redis.jobs == []


@pytest.mark.parametrize("path,body", CHAT + PLANS)
async def test_a_grant_is_enough(client, fake_db, ann, path, body):
    fake_db.seed("agent_access", {"user_id": "ann", "agent_id": HIDDEN})
    assert (await client.post(path, json=body)).status_code == 200


@pytest.mark.parametrize("path,body", CHAT + PLANS)
async def test_builders_use_every_agent(client, fake_db, ann, as_role, path, body):
    as_role("Builder", "ann")
    fake_db.tables["agent_access"] = []
    assert (await client.post(path, json=body)).status_code == 200


@pytest.mark.parametrize("user_id", ["bob", "", None])
async def test_a_plan_offers_no_agent_to_somebody_without_a_grant(ann, user_id):
    assert await _build_agents_catalogue(user_id, has_full_access=False) == []
