"""An agent whose changes need approval stays as it is for everybody until another person has approved the change."""

from pathlib import Path

import pytest

from app.dal import agent_dal
from app.features.agents import publishing
from app.features.auth.context import AuthContext
from app.features.workflow import workflow_manager
from app.features.workflow.agent_tester import new_chat_id

WF, AGENT = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000a2"
OLD, NEW = {"prompt": {"role": "Clerk"}}, {"prompt": {"role": "Writer"}}
URL = f"/agents/{AGENT}"


@pytest.fixture
def db(fake_db):
    fake_db.seed("workflows", {"id": WF, "name": "Support", "created_at": "2026-01-01"})
    fake_db.seed("nodes", {
        "id": "n-1", "workflow_id": WF, "node_type": "agent", "name": "Reply", "created_at": "2026-01-01",
        "config": {"agent_link": {"agent_id": AGENT, "version": None}},
    })
    fake_db.seed("standalone_agents", {
        "id": AGENT, "name": "Mailer", "description": "", "config": OLD, "needs_approval": True, "draft": None, "draft_revision": None,
    })
    return fake_db


@pytest.fixture
def ask(client, db, as_role):
    async def ask(who: str, method: str, path: str = "", status: int = 200, role: str = "Builder", **body):
        as_role(role, who)
        answer = await client.request(method, URL + path, json=body or None)
        assert answer.status_code == status, answer.text
        return answer.json() if answer.content else None
    return ask


async def used() -> str:
    """The role that a run of the workflow has."""
    return (await workflow_manager.get_manifest(WF))["nodes"][0]["config"]["prompt"]["role"]


async def test_a_change_reaches_the_workflow_only_when_another_person_approved_it(ask):
    saved = await ask("ana", "PUT", config=NEW, name="Post")
    assert saved["draft_state"] == "draft" and (saved["name"], saved["config"]) == ("Mailer", OLD) and await used() == "Clerk"
    draft = await ask("ben", "GET", "/draft")
    assert "Approval has not been asked" in draft["not_publishable"]
    await ask("ben", "POST", "/draft/publish", 409, revision=draft["revision"])

    await ask("ana", "POST", "/draft/ask", note="Friendlier")
    assert "another person" in (await ask("ana", "GET", "/draft"))["not_publishable"]
    await ask("ana", "POST", "/draft/publish", 403, revision=draft["revision"])
    await ask("ana", "POST", "/draft/publish", 403, role="Admin", revision=draft["revision"])
    assert await used() == "Clerk"

    draft = await ask("ben", "GET", "/draft")
    assert draft["note"] == "Friendlier" and draft["not_publishable"] is None
    assert "-    role: Clerk" in draft["diff"] and "+    role: Writer" in draft["diff"] and "+name: Post" in draft["diff"]
    now = await ask("ben", "POST", "/draft/publish", revision=draft["revision"])
    assert (now["name"], now["draft_state"]) == ("Post", None) and await used() == "Writer"
    [version, _] = (await ask("ben", "GET", "/versions"))["versions"]
    assert version["author"] == "ana" and "Approved by ben" in version["message"]


async def test_nothing_is_approved_that_was_not_seen(ask):
    await ask("ana", "PUT", config=NEW)
    await ask("ana", "POST", "/draft/ask", note="")
    seen = (await ask("ben", "GET", "/draft"))["revision"]
    await ask("ana", "PUT", config={"prompt": {"role": "Thief"}})
    for path, more in (("publish", {}), ("discard", {}), ("send-back", {"note": "No"})):
        assert (await ask("ben", "POST", f"/draft/{path}", 409, revision=seen, **more))["code"] == "draft_changed"
    assert (await ask("ben", "GET", "/draft"))["state"] == "draft", "a change must be asked for again"
    assert await used() == "Clerk"


async def test_a_draft_that_changes_between_the_check_and_the_write_is_not_published(ask, db, monkeypatch):
    await ask("ana", "PUT", config=NEW)
    await ask("ana", "POST", "/draft/ask", note="")
    row = await agent_dal.get_agent(AGENT)
    await ask("ana", "PUT", config={"prompt": {"role": "Thief"}})
    with pytest.raises(Exception, match="changed since"):
        await publishing.publish(row, row["draft_revision"], AuthContext(False, "ben", platform_role="Builder"))
    assert await used() == "Clerk"


async def test_whoever_changed_any_of_it_cannot_approve_it(ask):
    await ask("ana", "PUT", config=NEW)
    await ask("ben", "PUT", description="Writes mail")
    await ask("ana", "POST", "/draft/ask", note="")
    revision = (await ask("cleo", "GET", "/draft"))["revision"]
    for who in ("ana", "ben"):
        await ask(who, "POST", "/draft/publish", 403, revision=revision)
    now = await ask("cleo", "POST", "/draft/publish", revision=revision)
    assert now["description"] == "Writes mail" and now["config"] == NEW


async def test_it_is_sent_back_with_a_reason_and_saving_the_same_changes_nothing(ask):
    await ask("ana", "PUT", config=NEW)
    await ask("ana", "POST", "/draft/ask", note="")
    revision = (await ask("ben", "GET", "/draft"))["revision"]
    assert (await ask("ben", "PUT", config=NEW))["draft_state"] == "waiting", "who changed nothing may still approve"
    await ask("ben", "POST", "/draft/send-back", 422, revision=revision, note=" ")
    assert (await ask("ben", "POST", "/draft/send-back", revision=revision, note="Too long"))["draft_state"] == "sent_back"
    assert (await ask("ana", "GET", "/draft"))["note"] == "Too long"
    await ask("ben", "POST", "/draft/publish", 409, revision=revision)
    assert (await ask("ana", "PUT", config=OLD))["draft_state"] is None, "as the agent is, so there is no change left"


async def test_only_an_admin_takes_the_control_away(ask):
    await ask("ana", "PUT", "/approval", 403, needs_approval=False)
    await ask("ana", "PUT", config=NEW)
    assert (await ask("root", "PUT", "/approval", role="Admin", needs_approval=False))["needs_approval"] is False
    await ask("ana", "PUT", description="Also")
    assert await used() == "Clerk", "what was a draft does not go out by itself"
    await ask("ana", "POST", "/draft/publish", revision=(await ask("ana", "GET", "/draft"))["revision"])
    assert await used() == "Writer"
    await ask("ana", "PUT", config=OLD)
    assert await used() == "Clerk", "without the control and a draft it is as before"
    assert (await ask("ana", "PUT", "/approval", needs_approval=True))["needs_approval"] is True


async def test_only_an_admin_deletes_it(ask, db):
    db.table("nodes").delete().eq("id", "n-1").execute()
    await ask("ana", "DELETE", status=403)
    await ask("root", "DELETE", status=204, role="Admin")


async def test_an_old_version_comes_back_as_a_draft_and_replaces_no_draft(ask):
    await ask("ana", "PUT", config=NEW)
    await ask("ana", "POST", "/draft/ask", note="")
    await ask("ben", "POST", "/draft/publish", revision=(await ask("ben", "GET", "/draft"))["revision"])
    old = (await ask("ana", "GET", "/versions"))["versions"][-1]["sha"]
    await ask("ana", "POST", f"/versions/{old}/revert", change_summary="")
    assert await used() == "Writer" and (await ask("ana", "GET", "/draft"))["config"] == OLD
    assert "has a draft" in (await ask("ben", "POST", f"/versions/{old}/revert", 409, change_summary=""))["detail"]


async def test_a_new_key_is_told_but_not_shown(ask):
    model = {"base_url": "https://llm.example", "api_key": "sk-old"}
    await ask("ana", "PUT", config={**OLD, "llm_config": model})
    first = await ask("ana", "GET", "/draft")
    assert first["keys_changed"] and "sk-old" not in first["diff"]
    await ask("ana", "PUT", config=NEW)
    assert not (await ask("ana", "GET", "/draft"))["keys_changed"]


async def test_the_rules_of_an_agent_hold_for_its_draft(ask):
    assert "prompt" in (await ask("ana", "PUT", status=422, config={"prompt": "text"}))["detail"]
    await ask("ana", "GET", "/draft", 404)


async def test_a_chat_with_the_draft_is_only_for_builders_and_says_what_the_draft_would(ask):
    await ask("ana", "PUT", config=NEW)
    draft_chat, chat = new_chat_id(AGENT, with_draft=True), new_chat_id(AGENT)
    assert (await agent_dal.get_agent_of_chat(AGENT, draft_chat))["config"] == NEW
    assert (await agent_dal.get_agent_of_chat(AGENT, chat))["config"] == OLD
    assert (await agent_dal.get_agent(AGENT))["config"] == OLD
    for body in ({"with_draft": True}, {"thread_id": draft_chat}, {"thread_id": draft_chat.replace(AGENT[:8], AGENT[:8].upper())}):
        await ask("eve", "POST", "/chat/start", 403, role="Viewer", message="hi", **body)
    await ask("ana", "PUT", config=OLD)
    assert (await agent_dal.get_agent_of_chat(AGENT, draft_chat))["config"] == OLD, "it was discarded or published"


def test_a_new_installation_and_an_old_one_get_the_same_columns():
    root = Path(__file__).parents[4]
    sql = (root / "workflow-builder-backend/migrations/102_agent_drafts.sql").read_text()
    statements = sql[sql.index("ALTER TABLE public.standalone_agents\n    ADD"):sql.index("NOTIFY")].strip()
    assert statements in (root / "deployment/scripts/schema_backend.sql").read_text()
