"""The instructions of a toolkit are drafted from the tools its MCP server offers, without notes from the builder."""

import json
from types import SimpleNamespace

import pytest

from app.features.tools import tool_instructions
from tests.primary_model import answering, what_was_asked

TOOL = "00000000-0000-0000-0000-000000000001"
PATH = f"/tools/{TOOL}/instructions/draft"
SEARCH = SimpleNamespace(
    name="search", description="Searches the web.",
    args_schema={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
)


@pytest.fixture
def server(fake_db, as_role, monkeypatch):
    """The tools that the server of the toolkit offers. Change the list to change them."""
    as_role("Builder")
    fake_db.seed("tools", {"id": TOOL, "name": "Tavily", "source_tool": "", "tool_type": "mcp", "url": "https://mcp.example"})
    offered = [SEARCH]

    async def tools(cfg, *, user_id):
        assert user_id == "role-user"  # who asks, see ``as_role``
        return offered

    monkeypatch.setattr(tool_instructions, "_get_mcp_tools", tools)
    return offered


async def test_the_model_drafts_them_from_names_descriptions_and_inputs(client, fake_db, server, monkeypatch):
    asked = answering(fake_db, monkeypatch, "# Tavily\n## CAPABILITIES")
    answer = await client.post(PATH)
    assert answer.status_code == 200
    assert answer.json() == {"formatted_text": "# Tavily\n## CAPABILITIES"}
    [call] = asked
    text = what_was_asked(call)
    assert "search" in text and "Searches the web." in text and '"query"' in text
    assert call["messages"][0]["content"] == tool_instructions.PRETTIFY_SYSTEM_PROMPT


async def test_a_large_input_and_many_tools_are_cut_short(client, fake_db, server, monkeypatch):
    huge = {"type": "object", "properties": {f"p{i}": {"type": "string", "description": "x" * 50} for i in range(500)}}
    server[:] = [SimpleNamespace(name=f"tool_{i}", description="Does it.", args_schema=huge) for i in range(100)]
    asked = answering(fake_db, monkeypatch, "# Draft")
    assert (await client.post(PATH)).status_code == 200
    text = what_was_asked(asked[0])
    assert len(text) < 200_000
    assert "tool_99" in text  # named, though not described
    assert len(json.dumps(huge)) > tool_instructions.MAX_SCHEMA_CHARS


async def test_a_tool_without_an_input_schema_is_still_described(client, fake_db, server, monkeypatch):
    server[:] = [SimpleNamespace(name="ping", description="Answers.", args_schema=None)]
    asked = answering(fake_db, monkeypatch, "# Draft")
    assert (await client.post(PATH)).status_code == 200
    assert "ping" in what_was_asked(asked[0])


async def test_a_server_without_tools_gives_nothing_to_draft(client, fake_db, server, monkeypatch):
    server.clear()
    asked = answering(fake_db, monkeypatch, "# Draft")
    answer = await client.post(PATH)
    assert answer.status_code == 400 and "no tools" in answer.json()["detail"]
    assert asked == []


async def test_a_server_that_cannot_be_reached_is_told(client, fake_db, server, monkeypatch):
    async def fails(cfg, *, user_id):
        raise ConnectionError("refused")

    monkeypatch.setattr(tool_instructions, "_get_mcp_tools", fails)
    answer = await client.post(PATH)
    assert answer.status_code == 502 and "MCP connection failed" in answer.json()["detail"]


async def test_a_tool_that_does_not_exist(client, fake_db, as_role):
    as_role("Builder")
    assert (await client.post("/tools/00000000-0000-0000-0000-00000000dead/instructions/draft")).status_code == 404


async def test_personal_data_in_the_descriptions_stops_it(client, fake_db, server, monkeypatch):
    server[:] = [SimpleNamespace(name="ask", description="Mail ann@example.com for help.", args_schema={})]
    monkeypatch.setenv("PII_GUARD_ENABLED", "true")
    asked = answering(fake_db, monkeypatch, "# Draft")
    answer = await client.post(PATH)
    assert answer.status_code == 400 and "personal" in answer.json()["detail"]
    assert asked == []
