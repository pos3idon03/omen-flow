"""Approval guards cover ordinary and custom MCP tools once loaded."""

import pytest
from langchain_core.tools import StructuredTool

from app.features.tools import tool_manager
from app.graph.nodes.agent_node.schema_utils import GuardApprovalRequired
from app.graph.nodes.agent_node.tool_execution import (
    build_guard_lookup,
    execute_tool_calls,
)


def _tool(name: str) -> StructuredTool:
    async def _run(text: str = "x") -> str:
        return f"ran {name}"

    return StructuredTool.from_function(
        coroutine=_run, name=name, description=name,
    )


@pytest.fixture
def loaded(monkeypatch):
    async def _custom_mcp(cfg, **_):
        return [_tool("crm_create_record"), _tool("crm_list_records")]

    async def _builtin(cfg):
        return [_tool("word_create_document")]

    monkeypatch.setattr(tool_manager.mcp, "load_mcp_tool", _custom_mcp)
    monkeypatch.setitem(tool_manager.BUILTIN_LOADERS, "word_toolkit", _builtin)
    monkeypatch.setattr(tool_manager, "_register_builtin_loaders", lambda: None)

    async def _load():
        refs = [
            {"id": "skill-mcp", "name": "CRM", "url": "https://crm.example/mcp",
             "tool_type": "mcp", "source_tool": ""},
            {"id": "skill-word", "name": "Word", "tool_type": "langchain",
             "source_tool": "word_toolkit"},
        ]
        tools, _i, _m, name_to_skill, failed = (
            await tool_manager.get_tools_and_instructions_for_node(refs, user_id="")
        )
        assert failed == []
        flat = tool_manager.flatten_tools(tools)
        return {t.name: t for t in flat}, name_to_skill

    return _load


async def test_guard_applies_to_custom_mcp_and_builtin_write_tools(loaded):
    tool_map, name_to_skill = await loaded()
    approval = {
        "skill-mcp": {"enabled": True},
        "skill-word": {"enabled": True},
    }
    guards = build_guard_lookup(approval, name_to_skill)

    for name in ("crm_create_record", "word_create_document"):
        with pytest.raises(GuardApprovalRequired):
            await execute_tool_calls(
                [{"name": name, "args": {"text": "hi"}, "id": "c1"}],
                tool_map, "Agent", guard_configs=guards,
            )


async def test_guard_lets_unguarded_skills_through_but_no_custom_read(loaded):
    tool_map, name_to_skill = await loaded()
    guards = build_guard_lookup({"skill-mcp": {"enabled": True}}, name_to_skill)

    with pytest.raises(GuardApprovalRequired):
        await execute_tool_calls(
            [{"name": "crm_list_records", "args": {"text": "hi"}, "id": "c1"}],
            tool_map, "Agent", guard_configs=guards,
        )

    unguarded = await execute_tool_calls(
        [{"name": "word_create_document", "args": {"text": "hi"}, "id": "c2"}],
        tool_map, "Agent", guard_configs=guards,
    )
    assert "ran word_create_document" in unguarded[0].content
