"""An unexpected error can hold a prompt, an address or a key. Its text is in no answer and in no log of the route."""

import httpx
import pytest

from app.dal import agent_dal
from app.features.tools import tool_instructions
from app.features.workflow import workflow_manager
from app.main import app
from app.routes import tool_instructions as instruction_routes
from app.routes import tool_playground
from app.utils.errors import UNEXPECTED_MESSAGE

ID = "00000000-0000-0000-0000-000000000001"
SECRET = "purple elephant"
CALLS = {
    "new agent": ("POST", "/agents", {"name": "A", "config": {}}, None),
    "agent": ("PUT", f"/agents/{ID}", {"name": "B"}, None),
    "analysis": ("POST", f"/simulator/analyze/workflow/{ID}", {}, UNEXPECTED_MESSAGE),
    "playground": ("POST", f"/tools/{ID}/playground", {"prompt": "go"}, UNEXPECTED_MESSAGE),
    "instructions": ("POST", f"/tools/{ID}/instructions/prettify", {"raw_text": "x"}, UNEXPECTED_MESSAGE),
    "tools of a server": (
        "GET", f"/tools/{ID}/instructions/mcp-tools", None,
        "MCP connection failed: The server could not be reached, or did not answer as expected.",
    ),
}


@pytest.mark.parametrize("name", CALLS)
async def test_the_text_of_an_unexpected_error_is_in_no_answer(fake_db, monkeypatch, caplog, name):
    async def fails(*args, **kwargs):
        raise ValueError(SECRET)

    for owner, method in (
        (agent_dal, "create_agent"), (agent_dal, "update_agent"), (workflow_manager, "get_manifest"),
        (tool_playground, "run_playground"), (instruction_routes, "prettify_instructions"),
        (tool_instructions, "_get_mcp_tools"),
    ):
        monkeypatch.setattr(owner, method, fails)
    fake_db.seed("tools", {"id": ID, "name": "CRM", "url": "https://mcp.example", "api_key": ""})
    fake_db.seed("standalone_agents", {"id": ID, "name": "A", "description": "", "config": {}})
    method, path, body, said = CALLS[name]
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.request(method, path, json=body)
    assert response.status_code in (500, 502) and SECRET not in response.text
    if said:
        assert response.json()["detail"] == said
        assert SECRET not in "".join(r.getMessage() for r in caplog.records if r.name.startswith("app.routes"))
