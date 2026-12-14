"""A workflow that references a deleted tool still runs, with a warning."""

import logging

from langchain_core.messages import AIMessage, HumanMessage

from app.features.tools import tool_manager


async def test_missing_tool_is_skipped_with_a_warning(fake_db, caplog):
    refs = ["gone-123"]
    with caplog.at_level(logging.WARNING):
        resolved = await tool_manager._resolve_tool_refs(
            refs, workflow_id="wf-1", node_name="Writer",
        )
    assert resolved == []
    message = caplog.text
    assert "wf-1" in message and "Writer" in message and "gone-123" in message


async def test_present_tool_is_resolved_without_warning(fake_db, caplog):
    fake_db.table("tools").insert({"id": "here-1", "source_tool": "searxng_search"}).execute()
    with caplog.at_level(logging.WARNING):
        resolved = await tool_manager._resolve_tool_refs(
            ["here-1", "gone-123"], workflow_id="wf-1", node_name="Writer",
        )
    assert [c["id"] for c in resolved] == ["here-1"]
    assert "here-1" not in caplog.text
    assert "gone-123" in caplog.text


async def test_tools_and_instructions_survive_a_missing_tool(fake_db):
    tools, instructions, metadata, mapping, failed = (
        await tool_manager.get_tools_and_instructions_for_node(
            ["gone-123"], workflow_id="wf-1", node_name="Writer",
        )
    )
    assert (tools, instructions, metadata, mapping, failed) == ([], [], [], {}, [])


class _StubLLM:
    """Chat model that always answers ``done`` and never calls a tool."""

    def bind_tools(self, *_args, **_kwargs):
        return self

    def bind(self, *_args, **_kwargs):
        return self

    async def ainvoke(self, *_args, **_kwargs):
        return AIMessage(content="done")


async def test_agent_node_runs_when_its_only_tool_is_gone(fake_db, monkeypatch, caplog):
    from app.graph.nodes.agent_node import factory

    async def _build_llm(*_args, **_kwargs):
        return _StubLLM()

    async def _resolve_llm_config(_cfg):
        return {}

    async def _no_fallbacks(**_kwargs):
        return []

    monkeypatch.setattr(factory, "build_llm", _build_llm)
    monkeypatch.setattr(factory, "resolve_llm_config", _resolve_llm_config)
    monkeypatch.setattr(factory, "resolve_fallback_llm_rows", _no_fallbacks)

    node = await factory.create_agent_node({
        "node_name": "Writer",
        "_workflow_id": "wf-1",
        "skills": ["gone-123"],
        "prompt": {"task": "Say done"},
        "llm_config": {},
    })
    with caplog.at_level(logging.WARNING):
        result = await node({
            "messages": [HumanMessage(content="go")],
            "workflow_id": "wf-1",
            "thread_id": "t-1",
        })

    assert [m.content for m in result["messages"]] == ["done"]
    assert not any("tools_failed_to_load" in a for a in result.get("actions", []))
    assert "wf-1" in caplog.text and "Writer" in caplog.text and "gone-123" in caplog.text
