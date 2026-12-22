"""Memory consolidation: compresses accumulated memories into concise summaries.

When a workflow accumulates more than the consolidation threshold (default 50),
this task groups memories by type, asks the system LLM to produce condensed
summaries, inserts them, and deletes the originals once all of them are stored.
A failure on the way leaves duplicates, which the next time merges, and loses none.

Tool-scoped memories are consolidated per (memory_type, tool_id) so that
tool-level learnings remain correctly attributed after compression.
"""

from __future__ import annotations

import json
from typing import Any

from app.dal import memory_dal
from app.features.rag.embedding_manager import generate_embeddings
from app.features.settings.settings_manager import get_system_llm_config
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.features.workflow.memory_embedding import memory_embedding_model
from app.utils.errors import NoEmbeddingModelError
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import counted_as

logger = get_logger(__name__)

_CONSOLIDATION_PROMPT = """You consolidate workflow memories into concise summaries.

You will receive a list of memories of the same type, accumulated over many
workflow runs.  Your job is to merge them into 1-3 consolidated memories that
preserve the most important and actionable information.

Rules:
- Each consolidated memory should be max 300 characters
- Remove duplicates and near-duplicates
- Preserve specific tool names, parameter formats, and error patterns
- Discard memories that contradict more recent ones (later = more authoritative)
- Return a JSON array of objects with "content" keys

Example input:
[
  {"content": "Tool X requires ISO-8601 dates"},
  {"content": "Tool X needs dates in ISO-8601 format with timezone"},
  {"content": "Always retry Tool X calls on 429 errors"}
]

Example output:
[
  {"content": "Tool X requires ISO-8601 dates with timezone; retry on 429 errors"}
]"""


async def consolidate_memories(
    workflow_id: str,
    org_id: str,
) -> dict[str, Any]:
    """Consolidate memories for a workflow that exceeded the threshold.

    Groups by ``(memory_type, tool_id)`` so that tool-scoped memories are
    consolidated separately from workflow-scoped ones.
    """
    all_memories = await memory_dal.get_mergeable_memories(workflow_id)
    if not all_memories:
        return {"status": "skipped", "reason": "no_memories"}
    try:
        embedding_model = await memory_embedding_model()
    except NoEmbeddingModelError as exc:
        return _skipped(exc)

    grouped = _group_memories(all_memories)

    llm_config = await get_system_llm_config("primary")
    llm = init_chat_llm_from_db(llm_config)

    total_deleted = 0
    total_inserted = 0

    for (memory_type, tool_id), memories in grouped.items():
        if len(memories) <= 3:
            continue

        deleted, inserted = await _consolidate_and_replace(
            llm, embedding_model, memories,
            org_id=org_id,
            workflow_id=workflow_id,
            memory_type=memory_type,
            tool_id=tool_id,
            scope="tool" if tool_id else "workflow",
            label=f"workflow={workflow_id}",
        )
        total_deleted += deleted
        total_inserted += inserted

    return {
        "status": "completed",
        "deleted": total_deleted,
        "inserted": total_inserted,
    }


async def consolidate_tool_memories(
    tool_id: str,
    org_id: str,
) -> dict[str, Any]:
    """Consolidate memories scoped to a specific tool."""
    all_memories = await memory_dal.get_mergeable_tool_memories(tool_id)
    if not all_memories:
        return {"status": "skipped", "reason": "no_memories"}
    try:
        embedding_model = await memory_embedding_model()
    except NoEmbeddingModelError as exc:
        return _skipped(exc)

    grouped: dict[str, list[dict[str, Any]]] = {}
    for mem in all_memories:
        mtype = mem.get("memory_type", "lesson")
        grouped.setdefault(mtype, []).append(mem)

    llm_config = await get_system_llm_config("primary")
    llm = init_chat_llm_from_db(llm_config)

    total_deleted = 0
    total_inserted = 0

    for memory_type, memories in grouped.items():
        if len(memories) <= 3:
            continue

        deleted, inserted = await _consolidate_and_replace(
            llm, embedding_model, memories,
            org_id=org_id,
            workflow_id=None,
            memory_type=memory_type,
            tool_id=tool_id,
            scope="tool",
            label=f"tool={tool_id}",
        )
        total_deleted += deleted
        total_inserted += inserted

    return {
        "status": "completed",
        "deleted": total_deleted,
        "inserted": total_inserted,
    }


def _skipped(exc: NoEmbeddingModelError) -> dict[str, Any]:
    logger.warning("Memories are not consolidated and stay as they are: %s", exc.message)
    return {"status": "skipped", "reason": "no_embedding_model"}


def _group_memories(
    memories: list[dict[str, Any]],
) -> dict[tuple[str, str | None], list[dict[str, Any]]]:
    """Group memories by ``(memory_type, tool_id)``."""
    grouped: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
    for mem in memories:
        mtype = mem.get("memory_type", "lesson")
        tid = mem.get("tool_id") or None
        grouped.setdefault((mtype, tid), []).append(mem)
    return grouped


async def _consolidate_and_replace(
    llm: Any,
    embedding_model: str,
    memories: list[dict[str, Any]],
    *,
    org_id: str,
    workflow_id: str | None,
    memory_type: str,
    tool_id: str | None,
    scope: str,
    label: str,
) -> tuple[int, int]:
    """Consolidate a group of memories and replace originals. Returns (deleted, inserted)."""
    try:
        consolidated = await _consolidate_group(llm, memory_type, memories)
    except Exception as exc:
        logger.warning(
            "Consolidation failed for type=%s %s: %s",
            memory_type, label, type(exc).__name__,
        )
        return 0, 0

    if not consolidated:
        return 0, 0

    texts = [c["content"] for c in consolidated]
    try:
        embeddings = await generate_embeddings(texts, embedding_model=embedding_model)
    except Exception as exc:
        logger.warning("Consolidation embedding failed: %s", type(exc).__name__)
        return 0, 0

    rows = []
    for item, emb in zip(consolidated, embeddings):
        row: dict[str, Any] = {
            "org_id": org_id,
            "memory_type": memory_type,
            "scope": scope,
            "content": item["content"],
            "embedding": emb,
            "source_thread_id": "consolidation",
        }
        if workflow_id:
            row["workflow_id"] = workflow_id
        if tool_id:
            row["tool_id"] = tool_id
        rows.append(row)

    inserted = await memory_dal.insert_memories(rows)
    if inserted < len(consolidated):
        logger.warning(
            "Only %d of %d consolidated memories stored, the old ones stay (type=%s, %s)",
            inserted, len(consolidated), memory_type, label,
        )
        return 0, inserted
    deleted = await memory_dal.delete_merged_memories([str(m["id"]) for m in memories])

    logger.info(
        "Consolidated %d -> %d memories (type=%s, %s)",
        len(memories), inserted, memory_type, label,
    )
    return deleted, inserted


@counted_as("memory")
async def _consolidate_group(
    llm: Any,
    memory_type: str,
    memories: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Ask the LLM to consolidate a group of same-type memories."""
    from langchain_core.messages import HumanMessage, SystemMessage

    input_items = [
        {"content": m.get("content", "")}
        for m in memories
    ]
    response = await llm.ainvoke([
        SystemMessage(content=_CONSOLIDATION_PROMPT),
        HumanMessage(content=(
            f"Memory type: {memory_type}\n\n"
            f"Memories to consolidate ({len(input_items)} items):\n"
            f"{json.dumps(input_items, indent=2)}"
        )),
    ])

    content = extract_text_content(response.content)
    return _parse_consolidated(content)


def _parse_consolidated(content: str) -> list[dict[str, str]]:
    """Parse consolidated memory JSON from LLM output."""
    start = content.find("[")
    end = content.rfind("]")
    if start == -1 or end == -1:
        return []
    try:
        items = json.loads(content[start:end + 1])
    except json.JSONDecodeError:
        return []

    result = []
    for item in items:
        if isinstance(item, dict) and item.get("content", "").strip():
            result.append({"content": item["content"].strip()[:500]})
    return result
