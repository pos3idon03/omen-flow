"""A reviewer cannot be removed from a workflow, or added to a role, by someone without the right."""

import uuid

import pytest
from fastapi.routing import APIRoute

from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_admin_dep, require_builder_dep
from app.features.workflow import workflow_executor
from app.routes import (
    agent_access, agents, edges, exchange, nodes, operational_roles, prompts, tool_instructions, tool_playground, tools,
    versions, workflows,
)

ID = "00000000-0000-0000-0000-0000000000a1"
BUILD = [
    ("POST", "/workflows"), ("PUT", f"/workflows/{ID}"), ("DELETE", f"/workflows/{ID}"),
    ("PATCH", f"/workflows/{ID}/guardrails"),
    ("POST", f"/workflows/{ID}/nodes"), ("PUT", f"/workflows/{ID}/nodes/n"), ("DELETE", f"/workflows/{ID}/nodes/n"),
    ("PATCH", f"/workflows/{ID}/nodes/n/position"),
    ("POST", f"/workflows/{ID}/edges"), ("DELETE", f"/workflows/{ID}/edges/e"),
    ("POST", "/agents"), ("PUT", f"/agents/{ID}"), ("DELETE", f"/agents/{ID}"),
    ("POST", "/exchange/import"),
]
ROLES = [
    ("POST", "/operational-roles"), ("PUT", f"/operational-roles/{ID}"), ("DELETE", f"/operational-roles/{ID}"),
    ("POST", f"/operational-roles/{ID}/members"), ("DELETE", f"/operational-roles/{ID}/members/{ID}"),
    ("DELETE", f"/operational-roles/members/by-user/{ID}"),
]
LIBRARY = [
    ("POST", "/tools"), ("PUT", f"/tools/{ID}"), ("POST", f"/tools/{ID}/test"), ("DELETE", f"/tools/{ID}"),
    ("POST", f"/tools/{ID}/instructions/mcp-tools/invoke"), ("POST", f"/tools/{ID}/instructions/prettify"),
    ("POST", f"/tools/{ID}/playground"),
    ("POST", "/prompts"), ("PUT", f"/prompts/{ID}"), ("DELETE", f"/prompts/{ID}"),
    ("POST", f"/prompts/{ID}/versions/abc/revert"), ("POST", f"/tools/{ID}/versions/abc/revert"),
    ("PUT", f"/agent-access/user/{ID}"), ("POST", "/agent-access"), ("DELETE", f"/agent-access/{ID}"),
]
BODY = {"name": "x", "user_id": ID, "username": "u"}
LIBRARY_BODY = {
    **BODY, "agent_id": ID, "agents": [{"agent_id": ID}], "tool_name": "t", "raw_text": "r", "prompt": "p",
    "description": "new",
}


@pytest.fixture
def sign_in(monkeypatch):
    def as_(role, access=()):
        ctx = AuthContext(unrestricted=False, user_id=ID, platform_role=role, workflow_access=list(access))
        monkeypatch.setattr(AuthContext, "dev_unrestricted", classmethod(lambda cls: ctx))

    return as_


@pytest.fixture
def stored(fake_db):
    fake_db.seed("standalone_agents", {"id": ID, "name": "Mailer", "config": {}})
    fake_db.seed("nodes", {"id": "n", "workflow_id": ID, "name": "ask", "node_type": "human", "config": {}})
    fake_db.seed("operational_roles", {"id": ID, "name": "Finance"})
    fake_db.seed("operational_role_members", {"id": ID, "role_id": ID, "user_id": ID, "username": "u"})
    return fake_db


@pytest.fixture
def library(stored, monkeypatch):
    """Tools, prompts and grants, and the calls that reach a tool or a model."""
    stored.seed("tools", {"id": ID, "name": "Mail", "tool_type": "mcp", "url": "http://tool.example"})
    stored.seed("prompts", {"id": ID, "name": "Polite"})
    stored.seed("agent_access", {"id": ID, "user_id": ID, "agent_id": str(uuid.uuid4()), "username": "u"})
    stored.called = []

    def record(name, answer):
        async def call(*args, **kwargs):
            stored.called.append(name)
            return answer

        return call

    monkeypatch.setattr(tools, "test_tool_connection", record("test", {"success": True, "message": "ok"}))
    monkeypatch.setattr(tool_instructions, "invoke_mcp_tool", record("invoke", {"success": True}))
    monkeypatch.setattr(tool_instructions, "prettify_instructions", record("prettify", "text"))
    monkeypatch.setattr(tool_playground, "run_playground", record(
        "playground", {"thinking": "", "steps": [], "final_answer": "a", "success": True},
    ))

    async def none(*args, **kwargs):
        return []

    monkeypatch.setattr(versions.version_service, "revert", record("revert", {"name": "old"}))
    monkeypatch.setattr(versions.version_service, "get_history", none)
    return stored


@pytest.mark.parametrize("method,path", LIBRARY)
@pytest.mark.parametrize("role", [None, "Viewer", "Builder"])
async def test_only_builders_change_or_run_tools_prompts_and_grants(client, library, sign_in, method, path, role):
    sign_in(role)
    before = repr(library.tables)
    status = (await client.request(method, path, json=LIBRARY_BODY)).status_code
    changed = repr(library.tables) != before or bool(library.called)
    if role == "Builder":
        assert status in (200, 201, 204) and changed
    else:
        assert status == 403 and not changed


@pytest.mark.parametrize("path", ["/tools", "/prompts", f"/prompts/{ID}", "/agent-access", f"/agent-access/user/{ID}"])
async def test_everyone_may_still_read_them(client, library, sign_in, path):
    sign_in("Viewer")
    assert (await client.get(path)).status_code == 200


@pytest.mark.parametrize("method,path", BUILD + ROLES)
@pytest.mark.parametrize("role", [None, "Viewer"])
async def test_others_change_nothing(client, stored, sign_in, method, path, role):
    sign_in(role)
    before = repr(stored.tables)
    assert (await client.request(method, path, json=BODY)).status_code == 403
    assert repr(stored.tables) == before


@pytest.mark.parametrize("method,path", ROLES)
async def test_a_builder_cannot_change_reviewers(client, stored, sign_in, method, path):
    sign_in("Builder")
    before = repr(stored.tables)
    assert (await client.request(method, path, json=BODY)).status_code == 403
    assert repr(stored.tables) == before


@pytest.mark.parametrize("role", ["Admin", "SuperAdmin"])
async def test_an_admin_can(client, stored, sign_in, role):
    sign_in(role)
    assert (await client.delete(f"/operational-roles/{ID}/members/{ID}")).status_code == 204
    assert stored.rows("operational_role_members") == []
    assert (await client.put(f"/agents/{ID}", json={"name": "New"})).status_code == 200


async def test_a_builder_can_still_build(client, stored, sign_in):
    sign_in("Builder")
    assert (await client.put(f"/agents/{ID}", json={"name": "New"})).status_code == 200
    assert (await client.delete(f"/agents/{ID}")).status_code == 204


async def test_everyone_may_still_read_the_roles(client, stored, sign_in):
    sign_in("Viewer")
    assert (await client.get("/operational-roles")).status_code == 200


def test_no_route_of_these_files_is_forgotten():
    """A new route that changes something needs a check, or a place in the list of exceptions."""
    free = {  # running an agent, and the caller's own planner history
        "planner_stream", "create_planner_conversation", "update_planner_conversation", "delete_planner_conversation",
        "save_planner_message", "chat_stream", "resume_chat_stream", "delete_chat_thread",
    }
    for router in (
        *(m.router for m in (
            workflows, nodes, edges, agents, exchange, operational_roles,
            agent_access, tools, tool_instructions, tool_playground, prompts,
        )),
        versions.prompt_version_router, versions.tool_version_router,
    ):
        needed = require_admin_dep if router is operational_roles.router else require_builder_dep
        for route in router.routes:
            if isinstance(route, APIRoute) and route.methods & {"POST", "PUT", "PATCH", "DELETE"}:
                checks = [d.call for d in route.dependant.dependencies]
                assert needed in checks or route.endpoint.__name__ in free, route.path


async def test_chat_users_still_run_workflows_and_agents(client, stored, sign_in, monkeypatch):
    sign_in("Viewer", [{"workflow_id": ID, "access_level": "Executor"}])
    stored.seed("agent_access", {"user_id": ID, "agent_id": ID})

    async def execute(**kwargs):
        return {"thread_id": "t", "workflow_id": ID, "response": "ok", "node_outputs": [], "steps_executed": 1}

    async def stream(**kwargs):
        yield "data: {}\n\n"

    monkeypatch.setattr(workflow_executor, "execute_workflow", execute)
    monkeypatch.setattr(agents, "run_standalone_agent_stream", stream)
    assert (await client.post(f"/workflows/{ID}/execute", json={"message": "hi"})).status_code == 200
    assert (await client.post(f"/agents/{ID}/chat/stream", json={"message": "hi"})).status_code == 200
