"""Message scoping and context-window selection for agent nodes."""

import itertools
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.utils.agent_summary import format_agent_feedback_block
from app.utils.llm_compat import VendorAdapter

_MAX_TOOL_RESULT_CHARS = 12_000

_ORCHESTRATION_AGENT_TAGS = frozenset({"_evaluator", "_plan_router", "_final_response", "_clarifier"})
_PLAN_PREFIX_RE = re.compile(r"^\[(?:Plan|REPLAN|Evaluation)\b")


def strip_orchestration_messages(messages: list[Any]) -> list[Any]:
    """Remove evaluator, plan, and replan messages that are irrelevant to agents.

    Agent nodes should never see orchestration bookkeeping in their
    context window.  This strips:
    - AIMessages tagged with internal node names (_evaluator, _plan_router, etc.)
    - AIMessages whose content starts with [Plan], [REPLAN], or [Evaluation]
    - HumanMessages injected by the replan loop (containing REPLAN REQUIRED markers)
    """
    filtered: list[Any] = []
    for msg in messages:
        if isinstance(msg, AIMessage):
            agent_tag = (getattr(msg, "additional_kwargs", None) or {}).get("agent", "")
            if agent_tag in _ORCHESTRATION_AGENT_TAGS:
                continue
            content = getattr(msg, "content", "") or ""
            text = content if isinstance(content, str) else str(content)
            if _PLAN_PREFIX_RE.match(text.strip()):
                continue
        if isinstance(msg, HumanMessage):
            content = getattr(msg, "content", "") or ""
            text = content if isinstance(content, str) else str(content)
            if "[REPLAN REQUIRED]" in text or "[Supervisor Task — Retry]" in text:
                continue
        filtered.append(msg)
    return filtered


def select_uniform_window(
    messages: list[Any],
    max_context_messages: int,
    current_agent: str | None = None,
    *,
    include_peer_messages: bool = False,
) -> list[Any]:
    """Select the last N non-tool messages in chronological order.

    When *current_agent* is provided **and** *include_peer_messages* is
    ``False`` (default), AIMessages tagged with a different agent are
    excluded so the window is not dominated by peer output.

    When *include_peer_messages* is ``True``, peer agent AIMessages are
    kept so that sequential/dependent agents can see the actual output
    from their predecessors rather than relying solely on summarized
    feedback.

    HumanMessages (supervisor tasks, user queries) are always eligible.
    """
    recent: list[Any] = []
    for msg in reversed(messages):
        if isinstance(msg, (ToolMessage,)):
            continue
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            continue
        if (
            not include_peer_messages
            and current_agent
            and isinstance(msg, AIMessage)
        ):
            author = (getattr(msg, "additional_kwargs", None) or {}).get("agent", "")
            if author and author != current_agent:
                continue
        recent.append(msg)
        if len(recent) >= max_context_messages:
            break
    recent.reverse()
    return recent


def select_affinity_window(
    messages: list[Any],
    node_name: str,
    max_context_messages: int,
) -> list[Any]:
    """Select recent messages with affinity for the current agent's own output.

    Guarantees at least half the window comes from the agent's own prior
    messages (or HumanMessages), so a re-dispatched agent retains context
    from its previous run rather than being dominated by peer output.
    """
    own_recent: list[Any] = []
    other_recent: list[Any] = []
    for msg in reversed(messages):
        if isinstance(msg, (ToolMessage,)):
            continue
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            continue
        agent_author = (getattr(msg, "additional_kwargs", None) or {}).get("agent", "")
        if agent_author == node_name or isinstance(msg, HumanMessage):
            own_recent.append(msg)
        else:
            other_recent.append(msg)
        if len(own_recent) + len(other_recent) >= max_context_messages:
            break

    own_budget = min(len(own_recent), max(max_context_messages // 2, 3))
    other_budget = max_context_messages - own_budget
    selected = own_recent[:own_budget] + other_recent[:other_budget]

    msg_indices = {id(m): i for i, m in enumerate(messages)}
    selected.sort(key=lambda m: msg_indices.get(id(m), 0))
    return selected


def _cap_tool_result_content(messages: list[Any]) -> list[Any]:
    """Truncate oversized ToolMessage content to reduce token waste.

    Preserves the first ``_MAX_TOOL_RESULT_CHARS`` of each ToolMessage,
    appending a truncation notice when content is trimmed.
    """
    capped: list[Any] = []
    for msg in messages:
        if isinstance(msg, ToolMessage):
            content = getattr(msg, "content", "") or ""
            if isinstance(content, str) and len(content) > _MAX_TOOL_RESULT_CHARS:
                truncated = content[:_MAX_TOOL_RESULT_CHARS] + "\n... [truncated]"
                msg = ToolMessage(
                    content=truncated,
                    tool_call_id=getattr(msg, "tool_call_id", ""),
                    name=getattr(msg, "name", ""),
                )
        capped.append(msg)
    return capped


def format_agent_data_block(agent_data: dict[str, str]) -> str:
    """Format structured agent data as a readable key-value block."""
    lines = [f"  {k}: {v}" for k, v in agent_data.items()]
    return "[Data]\n" + "\n".join(lines)


def _resolve_effective_input_mode(
    input_mode: str | bool | None,
) -> str:
    """Normalize *input_mode* to one of ``"full"``, ``"scoped"``, ``"prompt_only"``.

    Accepts the legacy boolean ``include_source_context`` values for
    backward compatibility: ``True`` -> ``"full"``, ``False`` -> ``"scoped"``.
    """
    if isinstance(input_mode, bool):
        return "full" if input_mode else "scoped"
    if input_mode in ("full", "scoped", "prompt_only"):
        return input_mode
    return "full"


def build_scoped_context(
    messages: list[Any],
    instruction: str,
    node_name: str,
    max_context_messages: int = 10,
    agent_feedback: dict[str, Any] | None = None,
    current_agent: str | None = None,
    invocation_count: int = 0,
    agent_data: dict[str, str] | None = None,
    input_mode: str | bool = "full",
    available_tool_names: list[str] | None = None,
    *,
    include_source_context: bool | None = None,
) -> list[Any]:
    """Build a trimmed message list from the supervisor's focused instruction.

    Keeps the original user query, the most recent relevant messages, and
    appends the supervisor instruction as the final HumanMessage.  Nothing
    in the result depends on the vendor: each model's adapter prepares it.

    On re-dispatch (``invocation_count > 0``), a two-bucket approach
    guarantees at least half the context window comes from the agent's
    own prior messages, so it retains continuity of its previous work.

    ``agent_feedback`` from other agents is appended to the task message
    because tool outputs (e.g. signed download URLs) are not present in the
    trimmed message list.

    ``agent_data`` carries structured key-value pairs extracted by the
    supervisor from prior agent outputs (URLs, IDs, computed values).

    ``input_mode`` controls how much context the agent receives:

    - ``"full"`` — conversation history, user messages, feedback, task, data.
    - ``"scoped"`` — own prior messages (on re-dispatch), task, data, feedback.
    - ``"prompt_only"`` — only the task text and structured data.  No history,
      no cross-agent feedback, no prior messages.

    For backward compatibility, a boolean ``True`` maps to ``"full"`` and
    ``False`` maps to ``"scoped"``.  The legacy keyword ``include_source_context``
    is still accepted; when provided it overrides ``input_mode``.
    """
    if include_source_context is not None:
        effective_mode = _resolve_effective_input_mode(include_source_context)
    else:
        effective_mode = _resolve_effective_input_mode(input_mode)

    messages = strip_orchestration_messages(messages)

    include_feedback = effective_mode != "prompt_only"

    fb_block = (
        format_agent_feedback_block(
            agent_feedback if isinstance(agent_feedback, dict) else None,
            exclude_agent=current_agent,
            prefer_handoff=(effective_mode == "full"),
        )
        if include_feedback
        else ""
    )
    task_body = f"[Supervisor Task] {instruction}"
    if available_tool_names:
        tools_str = ", ".join(available_tool_names)
        task_body = (
            f"{task_body}\n\n[Available Tools]\n"
            f"You MUST use these tools by calling them directly (not describing them): "
            f"{tools_str}"
        )
    if agent_data:
        task_body = f"{task_body}\n\n{format_agent_data_block(agent_data)}"
    if fb_block:
        task_body = f"{task_body}\n\n{fb_block}"

    if effective_mode == "prompt_only":
        scoped = [HumanMessage(content=task_body)]
    elif effective_mode == "scoped":
        if invocation_count > 0:
            own_recent = select_affinity_window(
                messages, node_name, max_context_messages,
            )
        else:
            own_recent = []
        scoped = [*own_recent, HumanMessage(content=task_body)]
    else:
        if invocation_count > 0:
            recent = select_affinity_window(
                messages, node_name, max_context_messages,
            )
        else:
            recent = select_uniform_window(
                messages, max_context_messages,
                current_agent=current_agent,
                include_peer_messages=True,
            )

        recent = _cap_tool_result_content(recent)

        recent_ids = {id(m) for m in recent}
        all_user_queries = [
            msg for msg in messages if isinstance(msg, HumanMessage)
        ]
        missing_queries = [q for q in all_user_queries if id(q) not in recent_ids]

        scoped: list[Any] = list(missing_queries)
        scoped.extend(recent)
        scoped.append(HumanMessage(content=task_body))

    return scoped


def for_deep_agent(messages: list[Any], adapter: VendorAdapter, tool_map: dict[str, Any]) -> list[Any]:
    """These messages for the library of the deep mode, which calls the model itself.

    It always has tools of its own, so the model never gets an image beside no tool.
    """
    return adapter.prepare_messages(messages, [*tool_map, "write_todos"])


def unanswered(messages: list[Any]) -> list[HumanMessage]:
    """The messages of the user at the end: the request, and the task of the agent when it has one."""
    last = itertools.takewhile(lambda m: isinstance(m, HumanMessage), reversed(messages))
    return list(last)[::-1]
