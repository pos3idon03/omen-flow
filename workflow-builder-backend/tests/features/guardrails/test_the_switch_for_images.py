"""Images cannot be checked for personal data. A switch of the guard says whether they are held back, and it is off until somebody turns it on."""

import pytest
from langchain_core.messages import HumanMessage

from app.dal import workflow_dal
from app.features.workflow.llm_provider import guarded
from app.utils.config import get_pii_guard_config
from tests.features.guardrails.test_personal_data_stays_here import PICTURES, Model

WORKFLOW = "00000000-0000-0000-0000-0000000000a1"


@pytest.fixture
async def workflow(fake_db):
    """A workflow whose guard was saved before there was the switch."""
    await workflow_dal.create_workflow({
        "id": WORKFLOW, "name": "A", "description": "", "state": {}, "memory": {}, "created_at": "2026-01-01T00:00:00+00:00",
        "pii_guard_config": {"enabled": True, "strategy": "mask", "pii_types": ["email"]},
    })


async def test_it_is_saved_with_the_workflow_and_goes_where_the_workflow_goes(client, workflow):
    before = {"enabled": True, "strategy": "mask", "pii_types": ["email"]}
    changed = await client.patch(f"/workflows/{WORKFLOW}/guardrails", json={"hold_back_images": True})
    assert changed.json()["pii_guard_config"] == {**before, "hold_back_images": True}
    await client.patch(f"/workflows/{WORKFLOW}/guardrails", json={"strategy": "redact"})
    manifest = (await client.get(f"/workflows/{WORKFLOW}/manifest")).json()
    assert manifest["pii_guard_config"] == {**before, "strategy": "redact", "hold_back_images": True}
    changed = await client.patch(f"/workflows/{WORKFLOW}/guardrails", json={"hold_back_images": False})
    assert changed.json()["pii_guard_config"]["hold_back_images"] is False


@pytest.mark.parametrize(("value", "held"), [(None, False), ("false", False), ("true", True)])
async def test_the_server_has_it_too(monkeypatch, value, held):
    monkeypatch.setenv("PII_GUARD_ENABLED", "true")
    monkeypatch.delenv("PII_GUARD_HOLD_BACK_IMAGES", raising=False)
    if value:
        monkeypatch.setenv("PII_GUARD_HOLD_BACK_IMAGES", value)
    assert get_pii_guard_config()["hold_back_images"] is held
    model = Model()
    await guarded(model).ainvoke([HumanMessage([PICTURES[0]])])
    assert (PICTURES[0] in model.got[0].content) is not held
