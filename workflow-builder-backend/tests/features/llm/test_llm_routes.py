"""Who may compare models."""

import uuid

import pytest

from app.routes import llm as llm_routes

@pytest.fixture
def compared(monkeypatch):
    """The comparisons that were started."""
    started = []

    async def stream(**kwargs):
        started.append(kwargs)
        yield "data: {}\n\n"

    monkeypatch.setattr(llm_routes, "stream_llm_compare", stream)
    return started


COMPARE = {"llm_config_id": str(uuid.uuid4()), "message": "send it", "tool_ids": ["mail"]}


async def test_a_viewer_cannot_compare_models(client, as_role, compared):
    as_role("Viewer")
    assert (await client.post("/llm/configs/compare/stream", json=COMPARE)).status_code == 403
    assert compared == []


async def test_a_builder_compares_models_with_tools(client, as_role, compared):
    as_role("Builder")
    assert (await client.post("/llm/configs/compare/stream", json=COMPARE)).status_code == 200
    assert compared[0]["tool_ids"] == ["mail"]
