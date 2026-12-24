"""Generic WorkflowState TypedDict with annotated reducers for LangGraph."""

import operator
from typing import Annotated, Any, Dict, List, NotRequired, TypedDict

from langchain_core.messages import BaseMessage, ToolMessage

_TOOL_MSG_CHECKPOINT_LIMIT = 8000


def _add_and_compress_messages(
    left: List[BaseMessage],
    right: List[BaseMessage],
) -> List[BaseMessage]:
    """Append-reducer that also truncates large ToolMessage content.

    Within a single node execution the full tool result is available in
    the node's local ``messages`` list.  Truncation only kicks in when
    the state is merged/checkpointed, keeping checkpoint payloads small
    without affecting in-node LLM calls.
    """
    combined = list(left) + list(right)
    for i, msg in enumerate(combined):
        if (
            isinstance(msg, ToolMessage)
            and isinstance(getattr(msg, "content", None), str)
            and len(msg.content) > _TOOL_MSG_CHECKPOINT_LIMIT
        ):
            combined[i] = ToolMessage(
                content=msg.content[:_TOOL_MSG_CHECKPOINT_LIMIT] + "...[truncated]",
                tool_call_id=msg.tool_call_id,
                name=msg.name,
            )
    return combined


def _merge_dicts(left: dict[str, int], right: dict[str, int]) -> dict[str, int]:
    """Reducer that merges invocation count dicts, keeping the max for each key."""
    merged = dict(left)
    for k, v in right.items():
        merged[k] = max(merged.get(k, 0), v)
    return merged


def _merge_feedback(
    left: dict[str, Any],
    right: dict[str, Any],
) -> dict[str, Any]:
    """Reducer that deep-merges agent feedback dicts by agent name.

    Each agent writes ``{agent_name: {...feedback...}}``.  When multiple
    agents complete in parallel their updates are merged; for the same
    agent the latest write wins. What was said last stands last.
    """
    return {name: feedback for name, feedback in left.items() if name not in right} | right


def _union_int_lists(left: List[int], right: List[int]) -> List[int]:
    """Reducer that merges two int lists into a sorted de-duplicated union.

    Used for fields that need simple union semantics without versioning.
    """
    return sorted(set(left) | set(right))


# ── Versioned int-list reducer ───────────────────────────────────────

VersionedIntList = Dict[str, Any]
"""Shape: ``{"v": int, "items": List[int]}``."""


def _versioned_int_list_reducer(
    left: VersionedIntList,
    right: VersionedIntList,
) -> VersionedIntList:
    """Version-aware reducer for completed_steps.

    Format: ``{"v": <plan_version>, "items": <list of int indices>}``

    Semantics:
    - If one side has a strictly higher version the other side's items are
      discarded (the supervisor reset the plan via replan).
    - If both sides share the same version their items are unioned
      (parallel agents marking steps complete within the same plan epoch).
    - A plain ``List[int]`` or missing ``"v"`` key is treated as version 0
      for backward compatibility.
    """
    if isinstance(left, list):
        left = {"v": 0, "items": left}
    if isinstance(right, list):
        right = {"v": 0, "items": right}

    lv: int = left.get("v", 0)
    rv: int = right.get("v", 0)

    if rv > lv:
        return {"v": rv, "items": list(right.get("items", []))}
    if lv > rv:
        return {"v": lv, "items": list(left.get("items", []))}

    # Same version: union
    merged = sorted(set(left.get("items", [])) | set(right.get("items", [])))
    return {"v": lv, "items": merged}


def get_completed_steps(state: "WorkflowState") -> set[int]:
    """Extract the completed step indices from state, unwrapping the versioned dict."""
    raw = state.get("completed_steps") or {}
    if isinstance(raw, list):
        return set(raw)
    return set(raw.get("items", []))


def get_active_steps(state: "WorkflowState") -> list[int]:
    """Extract the active step indices from state, unwrapping the versioned dict."""
    raw = state.get("active_steps") or {}
    if isinstance(raw, list):
        return list(raw)
    return list(raw.get("items", []))


def get_plan_version(state: "WorkflowState") -> int:
    """Extract the current plan version from completed_steps."""
    raw = state.get("completed_steps") or {}
    if isinstance(raw, list):
        return 0
    return raw.get("v", 0)


def make_completed_steps(version: int, items: List[int]) -> VersionedIntList:
    """Build a versioned completed_steps value for state writes."""
    return {"v": version, "items": sorted(items)}


def make_active_steps(version: int, items: List[int]) -> VersionedIntList:
    """Build a versioned active_steps value for state writes."""
    return {"v": version, "items": sorted(items)}


def _replace_dicts(left: dict, right: dict) -> dict:
    """Reducer that merges dicts with right-side keys taking precedence.

    Used for per-agent state maps (instructions, data, flags) so that
    each node's partial update is merged rather than replacing the whole
    dict via last-write-wins.
    """
    merged = dict(left)
    merged.update(right)
    return merged


IN_APP = "chat"  # by a signed-in user, who may see what the tools have answered. Whoever starts a run says it


class WorkflowState(TypedDict):
    """State shared across all nodes during a workflow execution.

    Uses annotated reducers so that parallel node updates merge correctly.
    """
    messages: Annotated[List[BaseMessage], _add_and_compress_messages]
    query_parts: dict[str, Any]
    max_iterations: int
    invocations: Annotated[dict[str, int], _merge_dicts]
    actions: Annotated[List[str], operator.add]
    current_turn: int
    thread_id: NotRequired[str]
    run_id: NotRequired[str]
    workflow_id: NotRequired[str]
    agent_id: NotRequired[str]  # set instead when a standalone agent runs in its own chat
    waits_for: NotRequired[dict[str, Any] | None]  # the plan step that this agent runs for, see waiting_steps
    files_of: NotRequired[str]  # the thread whose files this agent works with, when it began as a step of a plan
    workflow_name: NotRequired[str]
    calls_of: NotRequired[dict[str, str]]  # the names (``source``, ``workflow_name``) that its calls of a model are logged by
    channel_id: NotRequired[str]
    channel_type: NotRequired[str]  # where the run was started: ``IN_APP``, or a channel, or empty when nobody said it
    soul_summary: NotRequired[str]
    memory_context: NotRequired[str]
    next_nodes: NotRequired[List[str]]
    trigger_context: NotRequired[dict[str, Any]]
    agent_instructions: NotRequired[Annotated[dict[str, str], _replace_dicts]]
    agent_data: NotRequired[Annotated[dict[str, dict[str, str]], _replace_dicts]]
    include_source_context: NotRequired[Annotated[dict[str, bool], _replace_dicts]]
    agent_input_mode: NotRequired[Annotated[dict[str, str], _replace_dicts]]
    agent_feedback: NotRequired[Annotated[dict[str, Any], _merge_feedback]]
    requester_user_id: NotRequired[str]
    generated_files: Annotated[List[dict[str, Any]], operator.add]

    plan: NotRequired[List[dict[str, Any]]]
    not_carried_out: NotRequired[List[str]]  # the open tasks of a plan that the supervisor has given up
    step_index: NotRequired[int]
    completed_steps: NotRequired[Annotated[VersionedIntList, _versioned_int_list_reducer]]
    active_steps: NotRequired[VersionedIntList]  # those of the last round alone, see steps_at_work
    evaluation_status: NotRequired[str]
    replan_context: NotRequired[str]
    sequential_eval_retries: NotRequired[Annotated[dict[str, int], _replace_dicts]]
