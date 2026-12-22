"""Helpers for distilling and injecting SOUL context into workflow runs."""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.features.settings.settings_manager import get_soul_description, get_system_llm_config
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.utils.logger import get_logger
from app.utils.model_calls import counted_as

logger = get_logger(__name__)

_SOUL_CACHE_MAX_SIZE = 64
_soul_summary_cache: OrderedDict[str, str] = OrderedDict()

_MAX_SOUL_CHARS = 12000
_MAX_FIELD_CHARS = 600
_MAX_MESSAGE_CHARS = 4000
_MAX_PAYLOAD_CHARS = 4000

_SOUL_SUMMARY_SYSTEM_PROMPT = """You distill company SOUL context for workflow execution.

You will receive:
1. The company's full SOUL markdown
2. The workflow definition
3. The current execution input

Your task:
- Select only the SOUL details that are directly relevant to this workflow run
- Focus on company facts, policies, tone, constraints, operating practices, locations, and domain context that would help agents act correctly
- Keep the output short and practical
- Preserve factual accuracy and do not invent details
- If nothing in the SOUL is relevant, return an empty string

Output rules:
- Return markdown only
- Prefer 3-8 short bullet points
- Do not repeat the user's request
- Do not include explanations about how you selected the content
- Do not mention sections that are irrelevant to this run"""


def append_relevant_company_context(prompt: str, soul_summary: str | None) -> str:
    """Append the distilled company context to a prompt when available."""
    summary = (soul_summary or "").strip()
    if not summary:
        return prompt

    section = f"## Relevant Company Context\n{summary}"
    if not prompt.strip():
        return section
    return f"{prompt.rstrip()}\n\n{section}"


def append_memory_context(prompt: str, memory_context: str | None) -> str:
    """Append cross-run memory context to a prompt when available."""
    ctx = (memory_context or "").strip()
    if not ctx:
        return prompt

    section = (
        "## Past Experience\n"
        "The following insights were learned from previous runs of this workflow. "
        "Use them to avoid repeating past mistakes and to apply proven strategies.\n\n"
        f"{ctx}"
    )
    if not prompt.strip():
        return section
    return f"{prompt.rstrip()}\n\n{section}"


async def build_soul_context_payload(
    manifest: dict[str, Any],
    *,
    user_message: str = "",
    event_payload: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Fetch full SOUL markdown and build a distilled execution-specific summary.

    Results are cached by a hash of the SOUL markdown and workflow
    structure so repeated runs of the same workflow skip the LLM call.
    """
    soul_markdown = (await get_soul_description()) or ""
    if not soul_markdown.strip():
        return {"soul_markdown": "", "soul_summary": ""}

    workflow_name = manifest.get("name", "")
    cache_key = _soul_cache_key(soul_markdown, workflow_name)

    cached = _soul_summary_cache.get(cache_key)
    if cached is not None:
        logger.info("SOUL summary cache hit for workflow '%s'", workflow_name)
        _soul_summary_cache.move_to_end(cache_key)
        return {"soul_markdown": soul_markdown, "soul_summary": cached}

    try:
        soul_summary = await summarize_soul_for_workflow(
            soul_markdown,
            manifest,
            user_message=user_message,
            event_payload=event_payload,
        )
    except Exception as exc:
        logger.warning("SOUL summarization failed; continuing without summary: %s", type(exc).__name__)
        soul_summary = ""

    if soul_summary:
        _soul_summary_cache[cache_key] = soul_summary
        if len(_soul_summary_cache) > _SOUL_CACHE_MAX_SIZE:
            _soul_summary_cache.popitem(last=False)

    return {
        "soul_markdown": soul_markdown,
        "soul_summary": soul_summary,
    }


def _soul_cache_key(soul_markdown: str, workflow_name: str) -> str:
    """Compute a cache key from the SOUL content and workflow identity."""
    raw = f"{soul_markdown}||{workflow_name}"
    return hashlib.sha256(raw.encode()).hexdigest()


def clear_soul_cache() -> None:
    """Clear the soul summary cache (e.g. after SOUL settings change)."""
    _soul_summary_cache.clear()
    logger.info("SOUL summary cache cleared")


@counted_as("company_context")
async def summarize_soul_for_workflow(
    soul_markdown: str,
    manifest: dict[str, Any],
    *,
    user_message: str = "",
    event_payload: dict[str, Any] | None = None,
) -> str:
    """Use the system LLM to distill relevant SOUL context for a workflow run."""
    if not soul_markdown.strip():
        return ""

    llm_config = await get_system_llm_config("primary")
    llm = init_chat_llm_from_db(llm_config)

    workflow_definition = _build_workflow_definition(manifest)
    execution_input = _build_execution_input(
        user_message=user_message,
        event_payload=event_payload,
    )

    response = await llm.ainvoke([
        SystemMessage(content=_SOUL_SUMMARY_SYSTEM_PROMPT),
        HumanMessage(content=(
            "## Workflow Definition\n"
            f"{workflow_definition}\n\n"
            "## Current Execution Input\n"
            f"{execution_input}\n\n"
            "## Full SOUL Markdown\n"
            f"{_truncate_text(soul_markdown.strip(), _MAX_SOUL_CHARS)}"
        )),
    ])
    return _stringify_model_output(getattr(response, "content", "")).strip()


def _build_workflow_definition(manifest: dict[str, Any]) -> str:
    node_summaries: list[dict[str, Any]] = []
    node_name_by_id = {
        str(node.get("id", "")): node.get("name", "")
        for node in manifest.get("nodes", [])
    }

    for node in manifest.get("nodes", []):
        node_type = str(node.get("node_type", "")).strip()
        if node_type in {"start", "end"}:
            continue

        config = node.get("config") or {}
        prompt = config.get("prompt") or {}
        prompt_summary = {
            key: _truncate_text(str(prompt.get(key, "")).strip(), _MAX_FIELD_CHARS)
            for key in ("role", "context", "task", "constraints", "structure")
            if str(prompt.get(key, "")).strip()
        }

        item: dict[str, Any] = {
            "name": _truncate_text(str(node.get("name", "")).strip(), _MAX_FIELD_CHARS),
            "type": node_type,
            "description": _truncate_text(str(node.get("description", "")).strip(), _MAX_FIELD_CHARS),
        }
        if prompt_summary:
            item["prompt"] = prompt_summary
        if node_type == "agent":
            item["execution_mode"] = config.get("execution_mode", "solo")
        if node_type == "rag":
            item["rag_store_id"] = str(config.get("rag_store_id", "")).strip()
        node_summaries.append(item)

    edge_summaries: list[str] = []
    for edge in manifest.get("edges", []):
        source = node_name_by_id.get(str(edge.get("source_id", "")), "")
        target = node_name_by_id.get(str(edge.get("target_id", "")), "")
        if not source or not target:
            continue
        condition = str(edge.get("condition", "")).strip()
        edge_summaries.append(
            f"{source} -> {target}" + (f" [{condition}]" if condition else "")
        )

    summary = {
        "workflow_name": _truncate_text(str(manifest.get("name", "")).strip(), _MAX_FIELD_CHARS),
        "workflow_description": _truncate_text(
            str(manifest.get("description", "")).strip(),
            _MAX_FIELD_CHARS,
        ),
        "nodes": node_summaries,
        "edges": edge_summaries[:30],
    }
    return json.dumps(summary, indent=2, ensure_ascii=True)


def _build_execution_input(
    *,
    user_message: str,
    event_payload: dict[str, Any] | None,
) -> str:
    payload: dict[str, Any] = {}
    if user_message.strip():
        payload["user_message"] = _truncate_text(user_message.strip(), _MAX_MESSAGE_CHARS)
    if event_payload:
        payload["trigger_payload"] = _truncate_json_value(event_payload)
    if not payload:
        return "{}"
    text = json.dumps(payload, indent=2, ensure_ascii=True)
    return _truncate_text(text, _MAX_PAYLOAD_CHARS)


def _stringify_model_output(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return str(content)


def _truncate_text(value: str, limit: int) -> str:
    text = value.strip()
    if len(text) <= limit:
        return text
    return f"{text[: max(limit - 15, 0)].rstrip()}...[truncated]"


def _truncate_json_value(value: Any) -> Any:
    if isinstance(value, str):
        return _truncate_text(value, _MAX_FIELD_CHARS)
    if isinstance(value, dict):
        return {
            str(key): _truncate_json_value(val)
            for idx, (key, val) in enumerate(value.items())
            if idx < 20
        }
    if isinstance(value, list):
        return [_truncate_json_value(item) for item in value[:20]]
    return value
