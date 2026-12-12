"""Shared utilities for graph node modules.

Consolidates duplicated helper functions used across supervisor_node,
agent_node, router_node, and final_response_node.
"""

import json
from typing import Any, Iterable

from langchain_core.messages import AIMessage, HumanMessage

from app.features.workflow.agent_text import NO_RESPONSE, last_agent_text
from app.graph.state import WorkflowState, get_active_steps, get_completed_steps
from app.utils.agent_summary import truncate_preserving_links
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)

_SYNTHESIS_MSG_CAP = 12_000
_OLDER_TURN_CAP = 1500
_MAX_RECENT_TURNS = 5


def normalize_node_name(name: str) -> str:
    """Lowercase, strip, and replace spaces/hyphens with underscores.

    Mirrors ``_safe_graph_name`` from the compiler so that LLM-returned
    names like ``"Research Agent"`` resolve to ``"research_agent"``.
    """
    return name.strip().lower().replace(" ", "_").replace("-", "_")


def steps_at_work(state: WorkflowState) -> dict[str, int]:
    """The index of the plan step that each agent works on, by the agent's normalized name.

    An agent works on one step at a time. State saved when it was given several at once
    names them all, but the agent was only told the last one.
    """
    plan, done = state.get("plan") or [], get_completed_steps(state)
    return {
        normalize_node_name(plan[i].get("agent_name", "")): i
        for i in sorted(get_active_steps(state)) if i not in done and i < len(plan)
    }


def task_of(step: dict[str, Any]) -> str:
    return step.get("task") or step.get("agent_name", "")


def open_tasks(state: WorkflowState, waiting: Iterable[str]) -> list[str]:
    """The tasks of the plan that are not carried out when the graph is cut off before the nodes in ``waiting``.

    A step that has run and only waits for its check is none, unless its agent reports
    a failure: who is told that it did not run asks for it again.
    """
    plan, done, feedback = state.get("plan") or [], get_completed_steps(state), state.get("agent_feedback") or {}
    ran = {
        i for agent, i in steps_at_work(state).items()
        if agent not in waiting and (feedback.get(agent) or {}).get("status") != "failure"
    }
    return [task_of(step) for i, step in enumerate(plan) if i not in done | ran]


def handoff_of(feedback: Any) -> str:
    """What an agent's feedback holds for the steps that need its result."""
    if not isinstance(feedback, dict):
        return ""
    return (feedback.get("handoff_output") or feedback.get("result_summary") or "").strip()


def parse_json_field(raw: str, fallback: Any = None) -> Any:
    """Safely parse a JSON string returned by the LLM, returning *fallback* on failure."""
    if not raw or not raw.strip():
        return fallback if fallback is not None else {}
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return fallback if fallback is not None else {}


def _segment_into_turns(messages: list) -> list[list]:
    """Split a message list into logical conversation turns.

    Each turn starts with a HumanMessage and includes all subsequent
    non-HumanMessages until the next HumanMessage.  Leading
    non-HumanMessages (before any HumanMessage) are attached to the
    first turn.
    """
    if not messages:
        return []
    turns: list[list] = []
    current: list = []
    for msg in messages:
        if isinstance(msg, HumanMessage) and current:
            turns.append(current)
            current = []
        current.append(msg)
    if current:
        turns.append(current)
    return turns


def filter_agent_messages(
    messages: list,
    *,
    cap: int = _SYNTHESIS_MSG_CAP,
    skip_internal_tags: bool = False,
    max_recent_turns: int = _MAX_RECENT_TURNS,
    older_turn_cap: int = _OLDER_TURN_CAP,
) -> list:
    """Extract user requests and final agent outputs with turn-aware condensation.

    **All** user HumanMessages are preserved so the supervisor always
    has the complete conversational intent.  Agent AIMessages are kept
    when they carry an ``agent`` tag and non-empty content.

    To control context growth in long conversations, agent responses in
    older turns (beyond *max_recent_turns* from the end) are truncated
    more aggressively using *older_turn_cap* instead of *cap*.  User
    queries and clarification messages are never truncated.

    Drops tool calls/results, supervisor routing messages, and
    intermediate conversation noise.

    When *skip_internal_tags* is True, agent tags starting with ``"_"``
    are excluded (used by final_response_node to omit internal nodes).
    """
    flat = _filter_messages_flat(messages, cap=0, skip_internal_tags=skip_internal_tags)

    if cap <= 0 and older_turn_cap <= 0:
        return flat

    turns = _segment_into_turns(flat)
    if not turns:
        return flat

    total_turns = len(turns)
    older_boundary = max(total_turns - max_recent_turns, 0)

    result: list = []
    for turn_idx, turn_msgs in enumerate(turns):
        effective_cap = older_turn_cap if turn_idx < older_boundary else cap
        for msg in turn_msgs:
            if isinstance(msg, HumanMessage):
                result.append(msg)
            elif isinstance(msg, AIMessage) and effective_cap > 0:
                content = extract_text_content(msg.content)
                if len(content) > effective_cap:
                    content = truncate_preserving_links(content, limit=effective_cap)
                    msg = AIMessage(
                        content=content,
                        additional_kwargs=dict(msg.additional_kwargs),
                    )
                result.append(msg)
            else:
                result.append(msg)
    return result


def _filter_messages_flat(
    messages: list,
    *,
    cap: int = 0,
    skip_internal_tags: bool = False,
) -> list:
    """Core filtering: keep all user queries + tagged agent outputs.

    Returns filtered messages without turn-aware truncation (caller
    applies caps via ``filter_agent_messages``).
    """
    filtered: list = []
    for msg in messages:
        if isinstance(msg, HumanMessage):
            filtered.append(msg)
        elif (
            isinstance(msg, AIMessage)
            and msg.additional_kwargs.get("agent")
            and getattr(msg, "content", None)
            and not getattr(msg, "tool_calls", None)
        ):
            agent_tag = msg.additional_kwargs.get("agent", "")
            if skip_internal_tags and agent_tag.startswith("_"):
                continue
            content = extract_text_content(msg.content)
            if content.strip() and content.strip() != "\u200b":
                if cap > 0 and len(content) > cap:
                    content = truncate_preserving_links(content, limit=cap)
                    msg = AIMessage(
                        content=content,
                        additional_kwargs=dict(msg.additional_kwargs),
                    )
                filtered.append(msg)
    return filtered


def fallback_last_ai_content(messages: list) -> str:
    """Return what an agent said last as a fallback when synthesis fails."""
    return last_agent_text(messages, with_questions=True) or NO_RESPONSE


async def build_base_llm(
    llm_config: dict[str, Any],
    pii_guard_config: dict[str, Any] | None = None,
) -> Any:
    """Resolve LLM config and return a chat LLM from DB or env default.

    Shared base path used by both supervisor and agent nodes (when no
    library-tool overrides are needed).  Non-chat model types (OCR,
    embedding, etc.) are silently replaced with the system primary LLM.
    """
    from app.features.settings.settings_manager import NON_CHAT_TYPES
    from app.features.workflow.llm_provider import resolve_llm_config, init_chat_llm_from_db

    llm_config = await resolve_llm_config(llm_config)

    if llm_config and (llm_config.get("type") or "") in NON_CHAT_TYPES:
        name = llm_config.get("name") or "unknown"
        logger.warning(
            "build_base_llm: '%s' (type: %s) is not a chat model; "
            "falling back to system primary LLM",
            name, llm_config.get("type"),
        )
        llm_config = None

    if not llm_config:
        from app.features.settings.settings_manager import get_system_llm_config
        system_row = await get_system_llm_config("primary")
        return init_chat_llm_from_db(system_row, pii_guard_config=pii_guard_config)
    return init_chat_llm_from_db(llm_config, pii_guard_config=pii_guard_config)


async def resolve_fallback_llm_rows(
    *,
    exclude_vendor: str,
    exclude_name: str,
    node_name: str,
    enabled: bool = True,
    disable_reason: str = "",
) -> list[dict[str, Any]]:
    """Fetch ordered fallback LLM config rows from system settings.

    Returns an empty list when fallback is disabled.  Logs the candidate
    list when rows are found.
    """
    if not enabled:
        reason = disable_reason or "disabled by configuration"
        logger.info("Node '%s': cross-model fallback %s", node_name, reason)
        return []

    from app.features.settings.settings_manager import get_fallback_llm_configs

    rows = await get_fallback_llm_configs(
        exclude_vendor=exclude_vendor,
        exclude_name=exclude_name,
    )
    if rows:
        ordered_models = [
            f"{(row.get('vendor_name') or '').strip()}/{(row.get('name') or '').strip()}"
            for row in rows
        ]
        logger.info(
            "Node '%s': cross-model fallback candidates (ordered): %s",
            node_name,
            ordered_models,
        )
    return rows
