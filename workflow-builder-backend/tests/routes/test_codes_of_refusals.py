"""A refusal carries a code beside its sentence, so that no screen compares the sentence."""

import json

import pytest

from app.features.auth import ownership
from app.features.workflow import workflow_executor
from app.utils import errors
from tests.features.auth.test_conversation_owners import (  # noqa: F401
    AGENT, CONV, ON_PLAN, PLANS, START, USE, WF, began, fill, own,
)

BUSY = "This conversation cannot be opened right now. Please try again in a moment."
CODES = {
    errors.ConversationNotFoundError: "conversation_not_found",
    errors.RunNotFoundError: "run_not_found",
    errors.OwnerUnknownError: "conversation_owner_unknown",
    errors.AgentNotAllowedError: "agent_not_allowed",
    errors.RightsNotCheckedError: "rights_not_checked",
}


def test_each_has_its_code():
    assert {kind: errors.code_of(kind()) for kind in CODES} == {kind: {"code": code} for kind, code in CODES.items()}


@pytest.mark.parametrize("method,path,body", [("POST", path, {**body, "thread_id": "{}"}) for path, body in START] + USE)
async def test_an_owner_that_nobody_can_tell(client, fake_db, began, as_role, monkeypatch, method, path, body):  # noqa: F811
    async def down():
        return True

    monkeypatch.setattr(ownership, "is_store_down", down)
    as_role("Builder", "bob")
    url, sent = fill(path, body, "t-old")
    response = await client.request(method, url, json=sent)
    assert (response.status_code, response.json()) == (503, {"detail": BUSY, "code": "conversation_owner_unknown"})


@pytest.mark.parametrize("path,body", [(f"/agents/{AGENT}/chat/stream", {"message": "hi"})] + [
    (path, body) for method, path, body in PLANS if method == "POST" and body and "plan" in body
])
async def test_an_agent_without_a_grant(client, fake_db, fake_redis, began, as_role, path, body):  # noqa: F811
    fake_db.seed("deep_agent_conversations", {"id": CONV, "user_id": "ann"})
    as_role("Viewer", "ann")
    response = await client.post(path, json=body)
    assert response.status_code == 403
    assert response.json() == {"detail": "Not allowed to use this agent", "code": "agent_not_allowed"}


@pytest.mark.parametrize("path,body", START)
async def test_a_route_passes_on_every_code(client, began, as_role, monkeypatch, path, body):  # noqa: F811
    """No route asks for the rights of a bot's owner today: only the bots do, and their sender gets a sentence."""
    async def refuse(*_):
        raise errors.RightsNotCheckedError()

    monkeypatch.setattr(ownership, "claim", refuse)
    as_role("Builder", "bob")
    response = await client.post(path, json=body)
    assert (response.status_code, response.json()["code"]) == (503, "rights_not_checked")


@pytest.mark.parametrize("method,change", [("get_conversation", "GET"), ("delete_conversation", "DELETE")])
async def test_a_plan_that_is_deleted_meanwhile(client, fake_db, as_role, monkeypatch, method, change):
    async def gone(*_, **__):
        return None

    fake_db.seed("deep_agent_conversations", {"id": CONV, "user_id": "ann"})
    monkeypatch.setattr(f"app.routes.deep_agent.dal.{method}", gone)
    as_role("Builder", "ann")
    response = await client.request(change, f"/deep-agent/conversations/{CONV}")
    assert (response.status_code, response.json()) == (
        404, {"detail": "Conversation not found", "code": "conversation_not_found"})


@pytest.mark.parametrize("kind", CODES)
async def test_the_event_of_a_stream_has_it_too(client, fake_db, fake_redis, as_role, monkeypatch, kind):
    async def refuse(*_, **__):
        raise kind()

    monkeypatch.setattr(workflow_executor, "_get_or_compile", refuse)
    as_role("Builder", "ann")
    own(fake_db, "t-1", "ann")
    response = await client.post(f"/workflows/{WF}/execute/stream", json={"message": "hi", "thread_id": "t-1"})
    last = [json.loads(x[6:]) for x in response.text.splitlines() if x.startswith("data: ")][-1]
    assert (last["type"], last["message"], last["code"]) == ("error", kind().message, CODES[kind])
