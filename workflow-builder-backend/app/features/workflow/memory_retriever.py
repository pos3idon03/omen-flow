"""Memory Retriever: injects relevant cross-run memories into new workflow runs.

Called at the start of each workflow execution to embed the user's query,
search for semantically similar memories, and format them into a context
string that agents and supervisors can consume.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from app.dal import memory_dal
from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.rag.embedding_manager import get_query_embedding
from app.features.workflow.memory_embedding import memory_embedding_model
from app.utils.errors import NoEmbeddingModelError
from app.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_TOP_K = int(os.getenv("MEMORY_RETRIEVAL_TOP_K", "5"))
_SIMILARITY_THRESHOLD = float(os.getenv("MEMORY_SIMILARITY_THRESHOLD", "0.3"))
_MAX_MEMORY_CHARS = 500


_withheld: ContextVar[bool] = ContextVar("memories_withheld", default=False)


_only_lent: ContextVar[frozenset[str]] = ContextVar("tools_only_lent", default=frozenset())


@contextmanager
def memories_for(agent_id: str | None, lent: Iterable[str] = ()) -> Iterator[None]:
    """Around the work of an agent. The general one gets no memories: everybody may use it, and they come from all runs.

    ``lent`` are the tools that a step of a plan gives the agent for that step only: theirs are not for it either.
    """
    token, lent_token = _withheld.set(agent_id == GENERAL_AGENT_ID), _only_lent.set(frozenset(lent))
    try:
        yield
    finally:
        _withheld.reset(token)
        _only_lent.reset(lent_token)


async def retrieve_relevant_memories(
    workflow_id: str,
    org_id: str,
    user_message: str,
    *,
    top_k: int = _DEFAULT_TOP_K,
    tool_ids: list[str] | None = None,
) -> str:
    """Retrieve and format relevant memories for a workflow run.

    Pinned memories are always included regardless of similarity.
    Similarity-matched memories fill the remaining slots up to top_k. Without an
    embedding model in the settings there are only the pinned ones.
    When *tool_ids* are provided, tool-scoped memories are fetched and
    merged (deduplicated) into the result.
    Returns a markdown-formatted string suitable for injection into a
    system prompt.  Returns empty string when no relevant memories exist.
    """
    if _withheld.get():
        return ""
    tool_ids = tool_ids or []

    pinned = await _fetch_pinned_memories(workflow_id, org_id)
    pinned_tool = await _fetch_pinned_tool_memories(tool_ids, org_id) if tool_ids else []
    all_pinned = _deduplicate(pinned + pinned_tool)
    pinned_ids = {str(m["id"]) for m in all_pinned}

    similarity_matched: list[dict[str, Any]] = []
    tool_similarity: list[dict[str, Any]] = []
    query_embedding = await _get_query_embedding_safe(user_message) if user_message.strip() else None
    if query_embedding is not None:
        similarity_matched = await _fetch_similarity_memories(
            workflow_id, org_id, query_embedding, top_k=top_k,
        )
        similarity_matched = [
            m for m in similarity_matched if str(m["id"]) not in pinned_ids
        ]

        if tool_ids:
            tool_similarity = await _fetch_tool_similarity_memories(
                tool_ids, org_id, query_embedding, top_k=top_k,
            )
            existing_ids = pinned_ids | {str(m["id"]) for m in similarity_matched}
            tool_similarity = [
                m for m in tool_similarity if str(m["id"]) not in existing_ids
            ]

    all_similarity = similarity_matched + tool_similarity
    combined = all_pinned + all_similarity
    if not combined:
        return ""

    _track_access(combined)

    formatted = _format_memories(all_pinned, similarity_matched, tool_similarity)
    logger.info(
        "Retrieved %d memories (%d pinned, %d workflow-sim, %d tool-sim) for workflow=%s (%d chars)",
        len(combined), len(all_pinned), len(similarity_matched),
        len(tool_similarity), workflow_id, len(formatted),
    )
    return formatted


async def fetch_recovery_memories(
    tool_ids: list[str],
    error_content: str,
    *,
    top_k: int = 3,
) -> str:
    """Fetch tool memories relevant to a specific tool failure.

    Used by the recovery path in solo_loop when a tool hits the permanent
    failure threshold.  Embeds *error_content* as the similarity query so
    returned memories are specific to the error pattern rather than the
    user's original request.

    Returns a formatted string of relevant memories, or empty string on
    any failure (non-fatal).
    """
    tool_ids = [id for id in tool_ids if id not in _only_lent.get()]
    if _withheld.get() or not tool_ids or not error_content.strip():
        return ""

    try:
        pinned = await _fetch_pinned_tool_memories(tool_ids, "default")

        query_embedding = await _get_query_embedding_safe(error_content)
        similarity: list[dict[str, Any]] = []
        if query_embedding is not None:
            try:
                results = await memory_dal.search_tool_memories(
                    tool_ids, "default", query_embedding, top_k=top_k,
                )
                similarity = _filter_by_similarity(results)
            except Exception as exc:
                logger.warning(
                    "Recovery memory similarity search failed (non-fatal): %s", type(exc).__name__,
                )

        pinned_ids = {str(m["id"]) for m in pinned}
        similarity = [m for m in similarity if str(m["id"]) not in pinned_ids]
        combined = _deduplicate(pinned + similarity)
        if not combined:
            return ""

        lines: list[str] = []
        for mem in combined:
            label = _TYPE_LABELS.get(mem.get("memory_type", ""), "Memory")
            content = mem.get("content", "")[:_MAX_MEMORY_CHARS]
            pin_tag = "PINNED " if mem.get("pinned") else ""
            lines.append(f"- **[{pin_tag}{label}]** {content}")

        logger.info(
            "Recovery memories: %d results for tool_ids=%s",
            len(combined), tool_ids,
        )
        return "\n".join(lines)

    except Exception as exc:
        logger.warning("fetch_recovery_memories failed (non-fatal): %s", type(exc).__name__)
        return ""


async def _fetch_pinned_memories(
    workflow_id: str, org_id: str,
) -> list[dict[str, Any]]:
    """Load all pinned workflow/org memories (always injected)."""
    try:
        return await memory_dal.get_pinned_memories(workflow_id, org_id)
    except Exception as exc:
        logger.warning("Pinned memory fetch failed (non-fatal): %s", type(exc).__name__)
        return []


async def _fetch_pinned_tool_memories(
    tool_ids: list[str], org_id: str,
) -> list[dict[str, Any]]:
    """Load all pinned tool-scoped memories."""
    if not tool_ids:
        return []
    try:
        return await memory_dal.get_pinned_tool_memories(tool_ids, org_id)
    except Exception as exc:
        logger.warning("Pinned tool memory fetch failed (non-fatal): %s", type(exc).__name__)
        return []


async def _fetch_similarity_memories(
    workflow_id: str,
    org_id: str,
    query_embedding: list[float],
    *,
    top_k: int,
) -> list[dict[str, Any]]:
    """Find the workflow-scoped memories that are similar to the user message."""
    try:
        results = await memory_dal.search_memories(
            workflow_id, org_id, query_embedding, top_k=top_k,
        )
    except Exception as exc:
        logger.warning("Memory retrieval search failed (non-fatal): %s", type(exc).__name__)
        return []

    if results:
        scores = [r.get("similarity", 0) for r in results]
        logger.info(
            "Memory similarity scores for workflow=%s: %s (threshold=%.2f)",
            workflow_id,
            [round(s, 4) for s in scores],
            _SIMILARITY_THRESHOLD,
        )

    filtered = _filter_by_similarity(results)
    if not filtered:
        logger.info(
            "No memories above similarity threshold %.2f for workflow=%s",
            _SIMILARITY_THRESHOLD, workflow_id,
        )
    return filtered


async def _fetch_tool_similarity_memories(
    tool_ids: list[str],
    org_id: str,
    query_embedding: list[float],
    *,
    top_k: int,
) -> list[dict[str, Any]]:
    """Find the tool-scoped memories that are similar to the user message."""
    if not tool_ids:
        return []

    try:
        results = await memory_dal.search_tool_memories(
            tool_ids, org_id, query_embedding, top_k=top_k,
        )
    except Exception as exc:
        logger.warning("Tool memory retrieval search failed (non-fatal): %s", type(exc).__name__)
        return []

    if results:
        scores = [r.get("similarity", 0) for r in results]
        logger.info(
            "Tool memory similarity scores: %s (threshold=%.2f)",
            [round(s, 4) for s in scores],
            _SIMILARITY_THRESHOLD,
        )

    return _filter_by_similarity(results)


def _filter_by_similarity(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only results above the similarity threshold."""
    return [
        r for r in results
        if r.get("similarity", 0) >= _SIMILARITY_THRESHOLD
    ]


def _deduplicate(memories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove duplicate memories by ID, preserving order."""
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for m in memories:
        mid = str(m.get("id", ""))
        if mid and mid not in seen:
            seen.add(mid)
            unique.append(m)
    return unique


_TYPE_LABELS = {
    "lesson": "Lesson",
    "tool_pattern": "Tool Pattern",
    "plan_outcome": "Plan Insight",
    "domain_insight": "Domain Insight",
}


def _format_memories(
    pinned: list[dict[str, Any]],
    workflow_similarity: list[dict[str, Any]],
    tool_similarity: list[dict[str, Any]] | None = None,
) -> str:
    """Format memories as a concise markdown block for prompt injection.

    Pinned memories appear first with a marker so the LLM knows they are
    human-curated and should take priority.  Tool-scoped memories are
    labelled with the tool scope so the LLM understands their provenance.
    """
    lines: list[str] = []

    for mem in pinned:
        label = _TYPE_LABELS.get(mem.get("memory_type", ""), "Memory")
        content = mem.get("content", "")[:_MAX_MEMORY_CHARS]
        scope_tag = _scope_tag(mem)
        lines.append(f"- **[PINNED {label}]{scope_tag}** {content}")

    for mem in workflow_similarity:
        label = _TYPE_LABELS.get(mem.get("memory_type", ""), "Memory")
        content = mem.get("content", "")[:_MAX_MEMORY_CHARS]
        lines.append(f"- **[{label}]** {content}")

    for mem in (tool_similarity or []):
        label = _TYPE_LABELS.get(mem.get("memory_type", ""), "Memory")
        content = mem.get("content", "")[:_MAX_MEMORY_CHARS]
        scope_tag = _scope_tag(mem)
        lines.append(f"- **[{label}]{scope_tag}** {content}")

    return "\n".join(lines)


def _scope_tag(mem: dict[str, Any]) -> str:
    """Build a short scope label for tool-scoped memories."""
    if mem.get("scope") == "tool" and mem.get("tool_id"):
        return " (tool-scoped)"
    return ""


def _track_access(memories: list[dict[str, Any]]) -> None:
    """Fire-and-forget access count increment."""
    ids = [str(m["id"]) for m in memories if m.get("id")]
    if ids:
        import asyncio

        async def _bump():
            try:
                await memory_dal.increment_access_count(ids)
            except Exception as exc:
                logger.debug("Access count increment failed: %s", type(exc).__name__)

        try:
            loop = asyncio.get_running_loop()
            loop.create_task(_bump())
        except RuntimeError:
            pass


async def _get_query_embedding_safe(user_message: str) -> list[float] | None:
    """Embed user message for similarity search, returning None on failure."""
    try:
        embedding_model = await memory_embedding_model()
        return await get_query_embedding(
            user_message[:2000],
            embedding_model=embedding_model,
        )
    except NoEmbeddingModelError as exc:
        logger.warning("No similar memories are searched: %s", exc.message)
        return None
    except Exception as exc:
        logger.warning("Memory retrieval embedding failed (non-fatal): %s", type(exc).__name__)
        return None
