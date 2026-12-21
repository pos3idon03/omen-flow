"""An MCP server that somebody added by its address: its row names no built-in source."""

from app.features.tools import tool_manager
from app.features.workflow.prompt_builder import build_tool_instructions, build_tool_registry
from app.features.workflow.tool_relevance import score_tool_relevance


async def test_an_agent_can_use_it(fake_db, monkeypatch):
    fake_db.table("tools").insert({
        "id": "own-1", "name": "My server", "source_tool": None, "tool_type": "mcp", "url": "https://mcp.example/mcp",
        "instructions": "Ask before you send.",
    }).execute()

    async def load(_cfg, **_):
        return None

    monkeypatch.setattr(tool_manager, "_load_tool_from_config", load)

    _, _, metadata, _, failed = await tool_manager.get_tools_and_instructions_for_node(["own-1"], user_id="")

    assert failed == []
    sources = score_tool_relevance("Send something", metadata)
    assert "Ask before you send." in build_tool_instructions(metadata, sources)
    assert "My server" in build_tool_registry(metadata)
