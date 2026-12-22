"""Memory Extractor: distils workflow run outcomes into persistent memories.

After a workflow completes (success, error, or interrupt), this module
analyses the run's messages, actions, plan, and agent feedback to extract
reusable lessons.  Each lesson is embedded and stored in the
``workflow_memories`` table for retrieval by future runs.

Designed to run asynchronously via the arq worker so extraction cost
does not affect user-facing latency.
"""

from __future__ import annotations

import json
import os
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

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

_MAX_SUMMARY_CHARS = 4000
_MAX_MEMORIES_PER_RUN = 5
_CONSOLIDATION_THRESHOLD = int(os.getenv("MEMORY_CONSOLIDATION_THRESHOLD", "50"))

_EXTRACTION_SYSTEM_PROMPT = """You extract reusable lessons from a completed workflow run.

You will receive a summary of a workflow execution including: the user's original
request, which agents ran, what tools were called, errors encountered, the plan
(if any), and the final outcome.

Your task: identify 1-5 **concise, actionable** memories that would help this
workflow perform better in future runs. Each memory should be self-contained
and useful without the original context.

Memory types:
- "lesson": Error recovery patterns, parameter format fixes, workarounds discovered
- "tool_pattern": Specific tool-calling knowledge ("Tool X requires ISO-8601 dates")
- "plan_outcome": Planning strategies that succeeded or failed for this task type
- "domain_insight": Domain facts discovered during execution (data formats, API quirks)

Output rules:
- Return a JSON array of objects with "memory_type" and "content" keys
- Each "content" should be max 200 characters, factual, and specific
- Always extract at least 1 memory about the task type and which agents/approach worked
- For error-free runs, record what strategy succeeded as a "plan_outcome"
- Do NOT include memories about the specific user data — only reusable patterns
- Do NOT repeat information already known from the workflow's system prompt
- If an "Available Tools" section is provided, and a memory is specifically about
  one or more of those tools, include a "tool_ids" key with an array of the
  corresponding tool IDs. Only use IDs from the provided list. Omit the key
  entirely when the memory is not tool-specific."""


async def extract_and_store_memories(
    workflow_id: str,
    org_id: str,
    thread_id: str,
    messages: list[dict[str, Any]],
    actions: list[str],
    plan: list[dict[str, Any]] | None = None,
    agent_feedback: dict[str, Any] | None = None,
    tool_map: dict[str, str] | None = None,
    pii_guard_config: dict[str, Any] | None = None,
) -> int:
    """Analyse a completed run and store extracted memories.

    *tool_map* is an optional ``{tool_id: tool_name}`` dict for tools
    that were active during the run.  When provided the LLM can tag
    memories with specific tool IDs so they become tool-scoped.
    ``pii_guard_config`` is that of the whole run.

    Returns the number of memories stored.
    """
    tool_map = tool_map or {}
    run_summary = _build_run_summary(messages, actions, plan, agent_feedback, tool_map)
    if not run_summary.strip():
        logger.info("No run content to extract memories from (workflow=%s)", workflow_id)
        return 0

    try:
        embedding_model = await memory_embedding_model()
    except NoEmbeddingModelError as exc:
        logger.warning("No memories are made of this run (workflow=%s): %s", workflow_id, exc.message)
        return 0

    logger.info(
        "Memory extraction for workflow=%s thread=%s (%d chars)", workflow_id, thread_id, len(run_summary),
    )

    try:
        raw_memories = await _extract_memories_via_llm(run_summary, pii_guard_config)
    except Exception as exc:
        logger.warning("Memory extraction LLM call failed (non-fatal): %s", type(exc).__name__)
        return 0

    if not raw_memories:
        logger.info("No memories extracted for workflow=%s thread=%s", workflow_id, thread_id)
        return 0

    valid_tool_ids = set(tool_map.keys())

    try:
        texts = [m["content"] for m in raw_memories]
        embeddings = await generate_embeddings(texts, embedding_model=embedding_model)
    except Exception as exc:
        logger.warning("Memory embedding failed (non-fatal): %s", type(exc).__name__)
        return 0

    rows = []
    tool_ids_seen: set[str] = set()
    for memory, embedding in zip(raw_memories, embeddings):
        mem_tool_ids = [
            tid for tid in memory.get("tool_ids", [])
            if tid in valid_tool_ids
        ]

        if mem_tool_ids:
            for tid in mem_tool_ids:
                tool_ids_seen.add(tid)
                rows.append({
                    "org_id": org_id,
                    "workflow_id": workflow_id,
                    "tool_id": tid,
                    "memory_type": memory["memory_type"],
                    "scope": "tool",
                    "content": memory["content"],
                    "embedding": embedding,
                    "source_thread_id": thread_id,
                })
        else:
            rows.append({
                "org_id": org_id,
                "workflow_id": workflow_id,
                "memory_type": memory["memory_type"],
                "scope": memory.get("scope", "workflow"),
                "content": memory["content"],
                "embedding": embedding,
                "source_thread_id": thread_id,
            })

    inserted = await memory_dal.insert_memories(rows)
    logger.info(
        "Stored %d memories for workflow=%s thread=%s",
        inserted, workflow_id, thread_id,
    )

    if workflow_id:
        count = await memory_dal.count_mergeable_memories(workflow_id)
        if count > _CONSOLIDATION_THRESHOLD:
            await _enqueue_consolidation(workflow_id, org_id)

    for tid in tool_ids_seen:
        tool_count = await memory_dal.count_mergeable_tool_memories(tid)
        if tool_count > _CONSOLIDATION_THRESHOLD:
            await _enqueue_tool_consolidation(tid, org_id)

    return inserted


@counted_as("memory")
async def _extract_memories_via_llm(run_summary: str, pii_guard_config: dict[str, Any] | None) -> list[dict[str, str]]:
    """Call the system LLM to extract structured memories from a run summary."""
    llm_config = await get_system_llm_config("primary")
    llm = init_chat_llm_from_db(llm_config, pii_guard_config)

    response = await llm.ainvoke([
        SystemMessage(content=_EXTRACTION_SYSTEM_PROMPT),
        HumanMessage(content=f"## Workflow Run Summary\n\n{run_summary}"),
    ])

    content = extract_text_content(response.content)
    return _parse_memory_json(content)


def _parse_memory_json(content: str) -> list[dict[str, Any]]:
    """Parse LLM output into validated memory dicts.

    Each dict contains ``memory_type``, ``content``, and optionally
    ``tool_ids`` (list of UUID strings).
    """
    content = content.strip()
    start = content.find("[")
    end = content.rfind("]")
    if start == -1 or end == -1:
        return []

    try:
        items = json.loads(content[start:end + 1])
    except json.JSONDecodeError:
        logger.warning("Failed to parse memory JSON from LLM output")
        return []

    valid_types = {"lesson", "tool_pattern", "plan_outcome", "domain_insight"}
    memories: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        mtype = item.get("memory_type", "").strip()
        mcontent = item.get("content", "").strip()
        if mtype not in valid_types or not mcontent:
            continue
        entry: dict[str, Any] = {
            "memory_type": mtype,
            "content": mcontent[:500],
        }
        raw_tool_ids = item.get("tool_ids")
        if isinstance(raw_tool_ids, list):
            entry["tool_ids"] = [
                str(tid).strip() for tid in raw_tool_ids if str(tid).strip()
            ]
        memories.append(entry)
        if len(memories) >= _MAX_MEMORIES_PER_RUN:
            break

    return memories


def _build_run_summary(
    messages: list[dict[str, Any]],
    actions: list[str],
    plan: list[dict[str, Any]] | None,
    agent_feedback: dict[str, Any] | None,
    tool_map: dict[str, str] | None = None,
) -> str:
    """Build a truncated text summary of the run for the extraction LLM."""
    parts: list[str] = []

    if tool_map:
        tool_lines = [f"  - {name} (id: {tid})" for tid, name in tool_map.items()]
        parts.append("**Available Tools:**\n" + "\n".join(tool_lines[:30]))

    user_query = _extract_user_query(messages)
    if user_query:
        parts.append(f"**User Request:** {user_query[:600]}")

    if actions:
        parts.append(f"**Actions taken:** {', '.join(actions[:30])}")

    errors = [a for a in actions if "failure" in a.lower() or "error" in a.lower()]
    if errors:
        parts.append(f"**Errors/Failures:** {', '.join(errors[:10])}")

    if plan:
        plan_lines = []
        for i, step in enumerate(plan[:10]):
            agent = step.get("agent_name", "?")
            task = step.get("task", "?")
            plan_lines.append(f"  {i+1}. {agent}: {task}")
        parts.append(f"**Plan:**\n" + "\n".join(plan_lines))

    if agent_feedback:
        fb_lines = []
        for agent_name, fb in list(agent_feedback.items())[:5]:
            if isinstance(fb, dict):
                status = fb.get("status", "")
                summary = fb.get("summary", "")[:200]
                fb_lines.append(f"  {agent_name}: [{status}] {summary}")
        if fb_lines:
            parts.append(f"**Agent Feedback:**\n" + "\n".join(fb_lines))

    agent_responses = _extract_agent_responses(messages)
    if agent_responses:
        parts.append(f"**Agent Outputs:**\n{agent_responses}")

    tool_info = _extract_tool_info(messages)
    if tool_info:
        parts.append(f"**Tool Calls:** {tool_info}")

    final_response = _extract_final_response(messages)
    if final_response:
        parts.append(f"**Final Response (excerpt):** {final_response[:400]}")

    summary = "\n\n".join(parts)
    return summary[:_MAX_SUMMARY_CHARS]


def _extract_agent_responses(messages: list[dict[str, Any]]) -> str:
    """Summarise per-agent outputs from the messages list."""
    lines: list[str] = []
    for msg in messages:
        role = msg.get("role", msg.get("type", ""))
        if role in ("ai", "assistant"):
            node = msg.get("node", "")
            content = msg.get("content", "")
            if isinstance(content, str) and content.strip():
                label = node or "agent"
                lines.append(f"  - [{label}] {content.strip()[:200]}")
    if not lines:
        return ""
    return "\n".join(lines[:15])


def _extract_user_query(messages: list[dict[str, Any]]) -> str:
    """Pull the first user message from serialized messages."""
    for msg in messages:
        role = msg.get("role", msg.get("type", ""))
        if role in ("human", "user"):
            content = msg.get("content", "")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                text_parts = [
                    p.get("text", "") for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                ]
                return " ".join(text_parts)
    return ""


def _extract_tool_info(messages: list[dict[str, Any]]) -> str:
    """Summarise tool calls and their success/failure status."""
    tool_calls: list[str] = []
    for msg in messages:
        role = msg.get("role", msg.get("type", ""))
        if role in ("ai", "assistant"):
            calls = msg.get("tool_calls", [])
            for tc in calls:
                name = tc.get("name", "unknown") if isinstance(tc, dict) else "unknown"
                tool_calls.append(name)
        elif role == "tool":
            name = msg.get("name", "")
            content = str(msg.get("content", ""))[:100]
            is_error = "error" in content.lower() or "failed" in content.lower()
            status = "FAILED" if is_error else "ok"
            tool_calls.append(f"{name}({status})")

    if not tool_calls:
        return ""
    return ", ".join(tool_calls[:20])


def _extract_final_response(messages: list[dict[str, Any]]) -> str:
    """Pull the last AI response."""
    for msg in reversed(messages):
        role = msg.get("role", msg.get("type", ""))
        if role in ("ai", "assistant"):
            content = msg.get("content", "")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def serialize_messages(messages: list) -> list[dict[str, Any]]:
    """Convert LangChain message objects to plain dicts for the worker queue."""
    serialized = []
    for msg in messages:
        entry: dict[str, Any] = {}
        if isinstance(msg, HumanMessage):
            entry["role"] = "human"
        elif isinstance(msg, AIMessage):
            entry["role"] = "ai"
            if hasattr(msg, "tool_calls") and msg.tool_calls:
                entry["tool_calls"] = [
                    {"name": tc.get("name", "") if isinstance(tc, dict) else getattr(tc, "name", "")}
                    for tc in msg.tool_calls
                ]
        elif isinstance(msg, ToolMessage):
            entry["role"] = "tool"
            entry["name"] = getattr(msg, "name", "")
        elif isinstance(msg, SystemMessage):
            entry["role"] = "system"
        else:
            entry["role"] = "unknown"

        content = getattr(msg, "content", "")
        if isinstance(content, str):
            entry["content"] = content[:1000]
        elif isinstance(content, list):
            entry["content"] = content
        else:
            entry["content"] = str(content)[:1000]

        serialized.append(entry)
    return serialized


async def _enqueue_consolidation(workflow_id: str, org_id: str) -> None:
    """Enqueue a memory consolidation job via arq."""
    try:
        from app.features.queue.redis_pool import redis_manager

        pool = redis_manager.arq_pool
        # None while this job waits, runs, or has ended within the hour that arq keeps its result.
        if await pool.enqueue_job("run_memory_consolidation", workflow_id, org_id, _job_id=f"memory_consolidation:{workflow_id}"):
            logger.info("Enqueued memory consolidation for workflow=%s", workflow_id)
    except Exception as exc:
        logger.warning("Failed to enqueue memory consolidation (non-fatal): %s", type(exc).__name__)


async def _enqueue_tool_consolidation(tool_id: str, org_id: str) -> None:
    """Enqueue a tool-scoped memory consolidation job via arq."""
    try:
        from app.features.queue.redis_pool import redis_manager

        pool = redis_manager.arq_pool
        # None while this job waits, runs, or has ended within the hour that arq keeps its result.
        if await pool.enqueue_job("run_tool_memory_consolidation", tool_id, org_id, _job_id=f"tool_memory_consolidation:{tool_id}"):
            logger.info("Enqueued tool memory consolidation for tool=%s", tool_id)
    except Exception as exc:
        logger.warning("Failed to enqueue tool memory consolidation (non-fatal): %s", type(exc).__name__)
