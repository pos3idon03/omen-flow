"""Liaison LLM: single structured routing decision (primary + up to 3 alternatives)."""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.dal import llm_dal
from app.utils.llm_compat import detect_vendor
from app.features.observability import activity_manager
from app.features.settings import settings_manager
from app.features.tracing.tracing_projects import get_orchestrator_project_name, project_scope
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.features.workflow.workflows_liaison_internal.routing_payload import (
    build_routing_payload_dict,
    routing_payload_to_llm_user_content,
)
from app.features.workflow.workflows_liaison_internal.types import (
    LiaisonRouteResult,
    LiaisonWorkflowRef,
    RoutingContextInput,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Internal routing only: do not apply global PII guardrails (they can redact or alter
# JSON payloads / UUIDs and break structured routing). User workflows still use per-node config.
_LIAISON_PII_GUARD: dict[str, Any] = {"enabled": False}

LIAISON_SYSTEM_PROMPT = """You are the workflows liaison routing agent. You receive a JSON payload \
describing the inbound channel, the user message, optional attachment summaries, optional follow-up \
routing context, optional conversation_history (previous user/assistant turns), and a list of \
candidate workflows (id, name, description).

Your task: pick exactly ONE best-matching workflow as primary_workflow_id, and up to THREE other \
distinct candidates as ranked_alternatives (ordered by relevance, most relevant first). \
Do not include the primary id in ranked_alternatives.

When conversation_history is present, use it to understand what the user is referring to. \
The user_message is the latest turn; conversation_history provides preceding context. \
A short follow-up like "do it" or "yes, proceed" should be interpreted in the context of the \
prior conversation turns.

Respond with ONLY a single JSON object (no markdown fences) with this exact shape:
{"primary_workflow_id":"<uuid or empty string>","ranked_alternatives":["<uuid>",...]}

Rules:
- primary_workflow_id must be one of the workflow ids from the payload, or "" if none fit.
- ranked_alternatives may have 0-3 entries; each must be a workflow id from the payload and \
must differ from primary_workflow_id.
- If there is only one plausible workflow, you may return that id as primary and [] for alternatives.
- If nothing fits, return {"primary_workflow_id":"","ranked_alternatives":[]}."""


def _valid_candidate_ids(workflows: list[LiaisonWorkflowRef]) -> set[str]:
    return {w.id for w in workflows}


def parse_liaison_response(
    content: str,
    valid_ids: set[str],
) -> LiaisonRouteResult:
    """Parse and validate LLM output against the candidate id set."""
    text = (content or "").strip()
    if not text:
        return LiaisonRouteResult.empty()

    # Strip optional ```json fences
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()

    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        brace = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", text, re.DOTALL)
        if not brace:
            logger.warning("Liaison: could not parse JSON from LLM output")
            return LiaisonRouteResult.empty()
        try:
            obj = json.loads(brace.group())
        except json.JSONDecodeError:
            logger.warning("Liaison: JSON decode failed after brace extract")
            return LiaisonRouteResult.empty()

    if not isinstance(obj, dict):
        return LiaisonRouteResult.empty()

    primary = obj.get("primary_workflow_id")
    primary_str = str(primary).strip() if primary is not None else ""
    if primary_str and primary_str not in valid_ids:
        primary_str = ""

    raw_alts = obj.get("ranked_alternatives")
    alts: list[str] = []
    if isinstance(raw_alts, list):
        for x in raw_alts:
            sid = str(x).strip()
            if sid in valid_ids and sid != primary_str and sid not in alts:
                alts.append(sid)
            if len(alts) >= 3:
                break

    if not primary_str:
        return LiaisonRouteResult(primary_workflow_id=None, ranked_alternatives=alts)

    return LiaisonRouteResult(primary_workflow_id=primary_str, ranked_alternatives=alts)


async def resolve_llm_row(
    llm_config_id: str | None,
) -> dict[str, Any] | None:
    """Load LLM config row from explicit id or primary system settings."""
    if llm_config_id:
        row = await llm_dal.get_llm_config(llm_config_id)
        if not row:
            logger.warning("Liaison: LLM config %s not found", llm_config_id)
        return row
    row = await settings_manager.get_system_llm_config("primary")
    if not row:
        logger.info("Liaison: no primary system LLM configured")
    return row


async def _resolve_fallback_rows(
    primary_row: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Load secondary/tertiary LLM config rows, excluding the primary."""
    exclude_vendor = str((primary_row or {}).get("vendor_name", "")).strip()
    exclude_name = str((primary_row or {}).get("name", "")).strip()
    try:
        return await settings_manager.get_fallback_llm_configs(
            exclude_vendor=exclude_vendor,
            exclude_name=exclude_name,
        )
    except Exception as exc:
        logger.warning("Liaison: failed to load fallback LLM configs: %s", exc)
        return []


_FALLBACK_TIER_LABELS = ("secondary", "tertiary", "fallback-3")


async def _try_liaison_call(
    llm_row: dict[str, Any],
    messages: list[Any],
    valid_ids: set[str],
    *,
    thread_id: str,
    activity_source: str,
    activity_actor: str,
    tier_label: str = "primary",
) -> LiaisonRouteResult | None:
    """Attempt a single liaison LLM call.  Returns ``None`` on failure."""
    started_at = datetime.now(UTC)
    try:
        llm = init_chat_llm_from_db(llm_row, pii_guard_config=_LIAISON_PII_GUARD)
        with project_scope(get_orchestrator_project_name()):
            response = await llm.ainvoke(messages)

        vendor_name = str(llm_row.get("vendor_name", ""))
        model_name = str(llm_row.get("name") or llm_row.get("model_name") or "")
        usage = await activity_manager.extract_usage_details(
            response,
            configured_vendor_name=vendor_name,
            configured_model_name=model_name,
            fallback_vendor_name=detect_vendor(llm_row),
        )
        await activity_manager.log_event(
            thread_id=thread_id,
            source=activity_source,
            event_type="llm_response",
            actor_name=activity_actor,
            node_name="workflows_liaison_internal",
            node_type="routing",
            model_name=usage.get("model_name", model_name),
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            total_tokens=usage.get("total_tokens", 0),
            prompt_tokens_cost=usage.get("prompt_tokens_cost", 0.0),
            completion_tokens_cost=usage.get("completion_tokens_cost", 0.0),
            total_cost=usage.get("total_cost", 0.0),
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )

        content = getattr(response, "content", "")
        return parse_liaison_response(str(content), valid_ids)
    except Exception as exc:
        logger.error(
            "Liaison LLM call failed [%s] (%s: %s)",
            tier_label, type(exc).__name__, exc,
        )
        return None


async def route_with_liaison_llm(
    *,
    channel: str,
    user_message: str,
    workflows: list[LiaisonWorkflowRef],
    llm_config_id: str | None,
    attachment_summaries: str | None = None,
    routing_context: RoutingContextInput | None = None,
    conversation_history: list[dict[str, str]] | None = None,
    activity_source: str = "liaison_routing",
    activity_actor: str = "workflows_liaison_internal",
) -> LiaisonRouteResult:
    """Run LLM call with fallback to secondary/tertiary on failure."""
    if not workflows:
        return LiaisonRouteResult.empty()

    if len(workflows) == 1:
        return LiaisonRouteResult(
            primary_workflow_id=workflows[0].id,
            ranked_alternatives=[],
        )

    llm_row = await resolve_llm_row(llm_config_id)
    if not llm_row:
        return LiaisonRouteResult.empty()

    payload = build_routing_payload_dict(
        channel=channel,
        user_message=user_message,
        workflows=workflows,
        attachment_summaries=attachment_summaries,
        routing_context=routing_context,
        conversation_history=conversation_history,
    )
    user_content = routing_payload_to_llm_user_content(payload)
    messages = [
        SystemMessage(content=LIAISON_SYSTEM_PROMPT),
        HumanMessage(content=user_content),
    ]

    thread_id = f"liaison-{uuid.uuid4().hex[:10]}"
    valid_ids = _valid_candidate_ids(workflows)

    result = await _try_liaison_call(
        llm_row, messages, valid_ids,
        thread_id=thread_id,
        activity_source=activity_source,
        activity_actor=activity_actor,
        tier_label="primary",
    )
    if result is not None:
        return result

    fallback_rows = await _resolve_fallback_rows(llm_row)
    for idx, fb_row in enumerate(fallback_rows):
        tier = _FALLBACK_TIER_LABELS[idx] if idx < len(_FALLBACK_TIER_LABELS) else f"fallback-{idx}"
        logger.info("Liaison: falling back to %s LLM for routing", tier)
        result = await _try_liaison_call(
            fb_row, messages, valid_ids,
            thread_id=thread_id,
            activity_source=activity_source,
            activity_actor=activity_actor,
            tier_label=tier,
        )
        if result is not None:
            return result

    logger.error("Liaison: all LLM tiers exhausted, returning empty result")
    return LiaisonRouteResult.empty()


def liaison_result_to_matches(
    workflows: list[dict[str, Any]],
    result: LiaisonRouteResult,
) -> tuple[dict[str, str] | None, list[dict[str, str]]]:
    """Map liaison result to API-style matched_workflow + alternatives."""
    wf_by_id = {str(w["id"]): w for w in workflows}

    def _to_match(wid: str) -> dict[str, str]:
        wf = wf_by_id[wid]
        return {
            "id": str(wf["id"]),
            "name": wf["name"],
            "description": wf.get("description", "") or "",
        }

    if not result.primary_workflow_id:
        return None, []

    matched = _to_match(result.primary_workflow_id)
    alts = [_to_match(wid) for wid in result.ranked_alternatives if wid in wf_by_id]
    return matched, alts
