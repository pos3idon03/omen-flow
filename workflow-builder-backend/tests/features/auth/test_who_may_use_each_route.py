"""Every route of the app has a decision on who may use it. A route that is not in the table fails here."""

import uuid

import jwt
import pytest
from fastapi.routing import iter_route_contexts

from app.features.auth.dependencies import (
    require_admin_dep, require_builder_dep, require_platform_user_dep,
)
from app.main import app

# public: no sign-in. anyone: every role, and it changes nothing that others use.
# own: every role, but only for what belongs to the caller. builder, admin: that role or higher.
TABLE = {
    "public": """
        GET /
        HEAD /
        GET /health
        POST /webhooks/telegram/{webhook_secret}
        GET /webhooks/queue/status
        POST /webhooks/slack/{event_key}/events
        POST /webhooks/slack/{event_key}/interactivity
        GET /metrics
        GET /storage/v1/object/sign/{bucket}/{path:path}
        HEAD /storage/v1/object/sign/{bucket}/{path:path}
    """,
    "anyone": """
        GET /workflows
        GET /workflows/{workflow_id}
        GET /workflows/{workflow_id}/manifest
        GET /workflows/{workflow_id}/nodes
        GET /workflows/{workflow_id}/edges
        GET /llm/configs
        GET /llm/vendors
        GET /llm/vendors/{vendor_id}
        GET /tools
        GET /channels
        GET /channels/{channel_id}
        GET /observability/summary
        GET /observability/token-usage
        GET /observability/usage-by-model
        GET /observability/usage-by-workflow
        GET /observability/usage-by-agent
        GET /observability/usage-other
        GET /observability/live-runs
        GET /observability/workflows
        GET /observability/workflows/{workflow_id}/avg-duration
        GET /observability/workflows/{workflow_id}
        GET /observability/workflows/{workflow_id}/traces
        GET /observability/agents
        GET /observability/agents/{agent_name}
        GET /observability/agents/{agent_name}/traces
        POST /attachments/refresh-url
        GET /prompts
        GET /prompts/{prompt_id}
        GET /prompts/{prompt_id}/uses
        GET /skills
        GET /skills/{skill_id}
        GET /skills/{skill_id}/uses
        GET /skills/{skill_id}/export
        POST /chat/generate-title
        GET /rag
        GET /rag/{store_id}
        GET /rag/{store_id}/status
        GET /rag/{store_id}/progress
        POST /rag/{store_id}/query
        GET /rag/{store_id}/graph-sample
        GET /rag/{store_id}/evaluate/history
        GET /rag/{store_id}/evaluate/latest
        GET /rag/{store_id}/evaluate/{run_id}
        GET /rag/{store_id}/ground-truth
        GET /departments
        GET /departments/{department_id}
        GET /office/job-positions
        GET /office/agents
        GET /office/status/stream
        GET /workflows/{workflow_id}/schedule
        GET /settings
        GET /templates
        GET /templates/{template_id}
        GET /templates/{template_id}/uses
        GET /agents
        GET /agents/{agent_id}
        GET /agents/{agent_id}/uses
        GET /operational-roles
        GET /operational-roles/{role_id}
        GET /agent-access
        GET /agent-access/user/{user_id}
        GET /job-positions
        GET /job-positions/{position_id}
        POST /export/message
        POST /export/conversation
        GET /prompts/{prompt_id}/versions
        GET /prompts/{prompt_id}/versions/{sha}
        GET /prompts/{prompt_id}/versions/{sha}/diff
        GET /tools/{tool_id}/versions
        GET /tools/{tool_id}/versions/{sha}
        GET /tools/{tool_id}/versions/{sha}/diff
        GET /agents/{agent_id}/versions
        GET /agents/{agent_id}/versions/{sha}
        GET /agents/{agent_id}/versions/{sha}/diff
        GET /skills/{skill_id}/versions
        GET /skills/{skill_id}/versions/{sha}
        GET /skills/{skill_id}/versions/{sha}/diff
        GET /simulator/suites
        GET /simulator/suites/{suite_id}
        GET /simulator/runs
        GET /simulator/runs/{run_id}
        GET /simulator/health/{entity_type}/{entity_id}
    """,
    "own": """
        POST /tools/{tool_id}/oauth/start
        POST /tools/oauth/finish
        GET /tools/oauth/connections
        DELETE /tools/{tool_id}/oauth/connection
        GET /connected-apps/accounts
        POST /connected-apps/finish
        POST /connected-apps/{toolkit}/connect
        DELETE /connected-apps/{toolkit}/connection
        POST /threads/{thread_id}/terminate
        GET /threads/{thread_id}/history
        GET /workflows/{workflow_id}/my-latest-run
        POST /runs/start
        POST /runs/resume
        POST /runs/requests/{request_id}/withdraw
        GET /runs/{run_id}/events
        GET /runs/{run_id}/status
        POST /runs/{run_id}/terminate
        POST /attachments/upload
        GET /chat/workflows
        POST /chat/route/start
        POST /chat/conversations
        GET /chat/conversations
        GET /chat/threads
        GET /chat/conversations/{chat_id}
        PATCH /chat/conversations/{chat_id}
        DELETE /chat/conversations/{chat_id}
        GET /chat/conversations/{chat_id}/messages
        POST /chat/conversations/{chat_id}/messages
        PATCH /chat/conversations/{chat_id}/messages/{message_id}
        POST /chat/conversations/{chat_id}/messages/{message_id}/close
        POST /agents/planner/start
        GET /agents/planner/conversations
        GET /agents/planner/conversations/{conversation_id}
        PATCH /agents/planner/conversations/{conversation_id}
        DELETE /agents/planner/conversations/{conversation_id}
        POST /agents/{agent_id}/chat/start
        POST /agents/{agent_id}/chat/{thread_id}/resume
        GET /agents/{agent_id}/chat/threads
        GET /agents/{agent_id}/chat/{thread_id}/history
        DELETE /agents/{agent_id}/chat/{thread_id}
        POST /deep-agent/plan/start
        POST /deep-agent/runs/start
        POST /deep-agent/runs/resume
        GET /deep-agent/runs/{run_id}/events
        GET /deep-agent/runs/{run_id}/status
        POST /deep-agent/runs/{run_id}/terminate
        POST /deep-agent/conversations
        GET /deep-agent/conversations
        GET /deep-agent/conversations/{conversation_id}
        PATCH /deep-agent/conversations/{conversation_id}
        DELETE /deep-agent/conversations/{conversation_id}
        POST /deep-agent/conversations/{conversation_id}/messages
        GET /approvals
        GET /approvals/categorised
        POST /approvals/{approval_id}/resolve
        GET /evaluations/{thread_id}
        GET /user-triggers/status
        POST /user-triggers/{service}/activate
        POST /user-triggers/{service}/pairing-code
        DELETE /user-triggers/{service}
        POST /user-triggers/{service}/deactivate
    """,
    "builder": """
        POST /workflow-planner/start
        GET /workflow-planner/conversations
        GET /workflow-planner/conversations/{conversation_id}
        DELETE /workflow-planner/conversations/{conversation_id}
        GET /workflow-planner/fingerprint/{workflow_id}
        POST /workflow-planner/conversations/{conversation_id}/messages/{message_id}/copy
        GET /tools/oauth/redirect-uris
        GET /tools/{tool_id}/instructions/mcp-tools
        GET /tools/{tool_id}/instructions/mcp-tools/{tool_name}/schema
        GET /governance/health
        POST /workflows
        PUT /workflows/{workflow_id}
        DELETE /workflows/{workflow_id}
        PATCH /workflows/{workflow_id}/guardrails
        POST /workflows/{workflow_id}/nodes
        PUT /workflows/{workflow_id}/nodes/{node_id}
        PATCH /workflows/{workflow_id}/nodes/{node_id}/position
        DELETE /workflows/{workflow_id}/nodes/{node_id}
        POST /workflows/{workflow_id}/nodes/{node_id}/test/stream
        POST /workflows/{workflow_id}/edges
        DELETE /workflows/{workflow_id}/edges/{edge_id}
        POST /llm/configs
        PUT /llm/configs/{config_id}
        DELETE /llm/configs/{config_id}
        POST /llm/configs/{config_id}/test
        POST /llm/configs/compare/stream
        POST /llm/configs/{config_id}/sample
        GET /llm/vendors/price
        GET /llm/vendors/model-info
        POST /llm/vendors
        PUT /llm/vendors/{vendor_id}
        DELETE /llm/vendors/{vendor_id}
        POST /tools
        PUT /tools/{tool_id}
        POST /tools/{tool_id}/test
        DELETE /tools/{tool_id}
        POST /tools/{tool_id}/instructions/mcp-tools/invoke
        POST /tools/{tool_id}/instructions/prettify
        POST /tools/{tool_id}/instructions/draft
        POST /tools/{tool_id}/playground
        POST /code-steps/generate
        POST /code-steps/test
        GET /channels/logs/recent
        POST /channels
        PUT /channels/{channel_id}
        DELETE /channels/{channel_id}
        POST /channels/{channel_id}/activate
        POST /channels/{channel_id}/deactivate
        POST /observability/live-runs/{thread_id}/force-stop
        POST /agents/similar
        PUT /agents/{agent_id}/approval
        GET /agents/{agent_id}/draft
        POST /agents/{agent_id}/draft/ask
        POST /agents/{agent_id}/draft/publish
        POST /agents/{agent_id}/draft/send-back
        POST /agents/{agent_id}/draft/discard
        POST /prompts
        PUT /prompts/{prompt_id}
        DELETE /prompts/{prompt_id}
        POST /skills
        POST /skills/upload
        POST /skills/import
        POST /skills/draft
        PUT /skills/{skill_id}
        DELETE /skills/{skill_id}
        POST /rag
        PUT /rag/{store_id}
        DELETE /rag/{store_id}
        POST /rag/{store_id}/documents
        DELETE /rag/{store_id}/documents/{doc_id}
        POST /rag/{store_id}/extract
        POST /rag/{store_id}/extract/cancel
        POST /rag/{store_id}/evaluate
        POST /rag/{store_id}/evaluate/{run_id}/baseline
        DELETE /rag/{store_id}/evaluate/{run_id}
        POST /rag/{store_id}/ground-truth
        PATCH /rag/{store_id}/ground-truth/{question_id}
        DELETE /rag/{store_id}/ground-truth/{question_id}
        POST /rag/{store_id}/ground-truth/generate
        POST /departments
        PUT /departments/{department_id}
        DELETE /departments/{department_id}
        PUT /workflows/{workflow_id}/schedule
        DELETE /workflows/{workflow_id}/schedule
        PUT /settings
        POST /settings/soul/draft
        POST /templates/upload
        POST /templates/palettes
        PATCH /templates/{template_id}
        DELETE /templates/{template_id}
        POST /agents
        PUT /agents/{agent_id}
        DELETE /agents/{agent_id}
        PUT /agent-access/user/{user_id}
        POST /agent-access
        DELETE /agent-access/{access_id}
        GET /workflows/{workflow_id}/memories
        POST /workflows/{workflow_id}/memories
        PATCH /workflows/{workflow_id}/memories/{memory_id}
        DELETE /workflows/{workflow_id}/memories/{memory_id}
        GET /tools/{tool_id}/memories
        POST /tools/{tool_id}/memories
        PATCH /tools/{tool_id}/memories/{memory_id}
        DELETE /tools/{tool_id}/memories/{memory_id}
        POST /job-positions
        PUT /job-positions/{position_id}
        DELETE /job-positions/{position_id}
        PUT /job-positions/{position_id}/workflows
        PUT /job-positions/{position_id}/agents
        POST /exchange/export
        POST /exchange/import
        POST /prompts/{prompt_id}/versions/{sha}/revert
        POST /tools/{tool_id}/versions/{sha}/revert
        POST /agents/{agent_id}/versions/{sha}/revert
        POST /skills/{skill_id}/versions/{sha}/revert
        POST /workflows/{workflow_id}/compile
        POST /simulator/analyze/{entity_type}/{entity_id}
        POST /simulator/suites
        PUT /simulator/suites/{suite_id}
        DELETE /simulator/suites/{suite_id}
        POST /simulator/suites/{suite_id}/run
        POST /simulator/runs/{run_id}/baseline
        POST /simulator/runs/{run_id}/export-phoenix
    """,
    "admin": """
        GET /connected-apps
        PUT /connected-apps/logs
        GET /connected-apps/available
        GET /connected-apps/{toolkit}/actions
        GET /connected-apps/{toolkit}/scopes
        PUT /connected-apps/{toolkit}/scopes
        PUT /connected-apps/{toolkit}
        DELETE /connected-apps/{toolkit}
        POST /operational-roles
        PUT /operational-roles/{role_id}
        DELETE /operational-roles/{role_id}
        POST /operational-roles/{role_id}/members
        DELETE /operational-roles/{role_id}/members/{member_id}
        DELETE /operational-roles/members/by-user/{user_id}
    """,
}

# Routes for anyone that are no GET: why they change nothing for others.
CHANGES_NOTHING = {
    "POST /attachments/refresh-url": "renews the address of a stored file",
    "POST /chat/generate-title": "asks a model",
    "POST /rag/{store_id}/query": "searches",
    "POST /export/message": "turns the text in the request into a file",
    "POST /export/conversation": "turns the text in the request into a file",
}

DECISIONS = {line.strip(): who for who, lines in TABLE.items() for line in lines.strip().splitlines()}
DOCUMENTATION = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}  # of FastAPI itself

RANK = {None: 0, "Viewer": 1, "Builder": 2, "Admin": 3, "SuperAdmin": 4}
NEEDS = {"public": 0, "anyone": 1, "own": 1, "builder": 2, "admin": 3}


def routes():
    for route in iter_route_contexts(app.routes):
        if route.path not in DOCUMENTATION:
            for method in route.methods:
                yield f"{method} {route.path}", route


def checks_of(dependant) -> set:
    found = set()
    for inner in dependant.dependencies:
        found |= {inner.call} | checks_of(inner)
    return found


def url_of(path: str) -> str:
    while "{" in path:
        start, end = path.index("{"), path.index("}")
        path = path[:start] + str(uuid.UUID(int=1)) + path[end + 1:]
    return path


def test_every_route_has_a_decision_and_every_decision_a_route():
    found = [name for name, _ in routes()]
    assert sorted(found) == sorted(DECISIONS), "add the new route to TABLE, or remove the old one"


def test_no_route_is_in_the_table_twice():
    assert len(DECISIONS) == sum(len(lines.strip().splitlines()) for lines in TABLE.values())


def test_what_changes_something_is_not_for_anyone():
    changing = {r for r, who in DECISIONS.items() if who == "anyone" and not r.startswith("GET ")}
    assert changing == set(CHANGES_NOTHING)


@pytest.mark.parametrize("name,route", [pytest.param(n, r, id=n) for n, r in sorted(routes(), key=lambda x: x[0])])
def test_a_route_asks_for_the_role_of_the_table(name, route):
    checks = checks_of(route.dependant) if getattr(route, "dependant", None) else set()
    who = DECISIONS.get(name, "nobody")
    assert (require_platform_user_dep in checks) == (who != "public")
    assert (require_builder_dep in checks) == (who == "builder")
    assert (require_admin_dep in checks) == (who == "admin")


REFUSED = [
    (name, role) for name, who in DECISIONS.items() for role in RANK if RANK[role] < NEEDS[who]
]


@pytest.mark.parametrize("name,role", REFUSED)
async def test_a_lower_role_is_refused_and_changes_nothing(client, fake_db, fake_redis, as_role, name, role):
    as_role(role)
    method, path = name.split()
    response = await client.request(method, url_of(path))
    assert response.status_code == 403
    assert fake_db.tables == {} and fake_redis.jobs == []


@pytest.mark.parametrize("name", [n for n, who in DECISIONS.items() if who in ("builder", "admin") and "GET " not in n])
async def test_the_role_of_the_table_is_let_in(client, fake_db, fake_redis, as_role, name):
    """Past the check it meets a missing body or a thing that does not exist."""
    as_role("Builder" if DECISIONS[name] == "builder" else "Admin")
    method, path = name.split()
    assert (await client.request(method, url_of(path))).status_code not in (401, 403)


@pytest.mark.parametrize("header", [{}, {"Authorization": "Basic YTpi"}, {"Authorization": "Bearer made.up.token"}])
@pytest.mark.parametrize("name", [n for n, who in DECISIONS.items() if who != "public"])
async def test_without_a_valid_sign_in_there_is_nothing(client, fake_db, monkeypatch, name, header):
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    monkeypatch.setenv("JWT_SECRET", "s" * 32)
    method, path = name.split()
    response = await client.request(method, url_of(path), headers=header)
    assert response.status_code == 401 and fake_db.tables == {}


@pytest.mark.parametrize("claims,status", [
    ({"platform_role": "Builder"}, 422),  # let in: the body is missing
    ({"platform_role": "Viewer"}, 403),
    ({"platform_role": "builder"}, 403),  # no such role
    ({"platform_role": "Owner"}, 403),
    ({"platform_role": ""}, 403),
    ({"platform_role": None}, 403),
    ({}, 403),
])
async def test_the_role_is_that_of_the_token(client, fake_db, monkeypatch, claims, status):
    import time

    monkeypatch.setenv("ENFORCE_AUTH", "true")
    monkeypatch.setenv("JWT_SECRET", "s" * 32)
    token = jwt.encode({"sub": "u-1", "auth_time": time.time(), "exp": time.time() + 60, **claims}, "s" * 32, "HS256")
    response = await client.put("/settings", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == status and fake_db.tables == {}
