"""An id that is no UUID belongs to nothing. Postgres refuses it, and every route says "not found" or shows nothing."""

import re

import pytest
from fastapi.routing import iter_route_contexts

from app.main import app
from app.features.versioning.git_repo import version_repo
from tests import fakes

UUIDS = {"id", "workflow_id", "agent_id", "role_id", "rag_store_id", "prompt_id", "conversation_id", "suite_id"}
# These wait for events, ask another service, or have one sentence for every fault.
OTHERS = re.compile("stream|progress|events|mcp-tools|observability")


def routes() -> list[tuple[str, str]]:
    """Whatever reads or deletes by an id in its path, as the app has it."""
    return sorted({
        (method, route.path) for route in iter_route_contexts(app.routes) for method in getattr(route, "methods", None) or ()
        if method in ("GET", "DELETE") and "{" in route.path and not OTHERS.search(route.path)
    })


@pytest.fixture
def strict(monkeypatch, tmp_path):
    """Every table refuses other texts in the columns of ids, as Postgres does."""
    class Every(dict):
        def get(self, table, default=None):
            return UUIDS | super().get(table, set())

    monkeypatch.setattr(version_repo, "_path", str(tmp_path))
    monkeypatch.setattr(version_repo, "_repo", None)
    monkeypatch.setattr(fakes, "_UUID_COLUMNS", Every(fakes._UUID_COLUMNS))


def test_the_app_has_such_routes():
    assert len(routes()) > 60


@pytest.mark.parametrize("value", ["no-uuid", "undefined", "%F0%9F%98%80", "' or 1=1 --", "0" * 5000])
async def test_none_of_them_breaks(client, fake_db, fake_redis, strict, value):
    broken = {}
    for method, path in routes():
        response = await client.request(method, re.sub(r"\{[^}]+\}", value, path))
        if response.status_code >= 500 or "uuid" in response.text.replace("no-uuid", ""):
            broken[f"{method} {path}"] = response.text[:100]
    assert broken == {}
