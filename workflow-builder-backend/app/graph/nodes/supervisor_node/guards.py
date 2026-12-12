"""Human-in-the-loop guard handlers for the supervisor node."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from app.graph.nodes.node_utils import normalize_node_name
from app.graph.state import WorkflowState
from app.utils.logger import get_logger

logger = get_logger(__name__)


def handle_pending_guard(
    state: WorkflowState,
    node_name: str,
    graph_name: str,
    my_count: int,
) -> dict[str, Any] | None:
    """Check for unapproved guard/tool-failure requests and pause the graph.

    Agent nodes running in a supervisor fan-out cannot reliably call
    ``interrupt()`` themselves (the graph does not pause in parallel
    steps).  Instead they append guard data to ``pending_guard_approval``.
    The supervisor picks up the first unapproved request and calls
    ``interrupt()`` at its own level, which **does** pause the graph.

    Handles two item types:
    - ``"guard"``: write-tool approval requests.
    - ``"tool_failure"``: permanent tool errors escalated for human guidance.

    On resume the human's decision is returned by ``interrupt()``.
    """
    from langgraph.types import interrupt

    pending = state.get("pending_guard_approval", [])
    handled_ids = set(state.get("handled_guard_ids", []))
    approved_names = set(state.get("approved_guard_tools", []))
    unapproved = [
        g for g in pending
        if g.get("guard_id") not in handled_ids
        and g.get("tool_name") not in approved_names
    ]

    if not unapproved:
        return None

    guard = unapproved[0]
    item_type = guard.get("type", "guard")

    if item_type == "tool_failure":
        return _handle_tool_failure_interrupt(
            guard, node_name, graph_name, my_count, interrupt,
        )

    logger.info(
        "Supervisor '%s' handling guard approval for tool '%s' (agent '%s')",
        node_name, guard.get("tool_name"), guard.get("node"),
    )

    approval = interrupt(guard)
    approval_str = str(approval).strip().lower()

    agent_graph_name = normalize_node_name(guard.get("node", ""))
    guard_id = guard.get("guard_id", "")

    if approval_str in ("approved", "yes", "true", "approve"):
        logger.info("Guard approved for tool '%s'", guard.get("tool_name"))
        result: dict[str, Any] = {
            "invocations": {graph_name: my_count + 1},
            "current_turn": my_count + 1,
            "evaluation_status": "",
            "replan_context": "",
            "approved_guard_tools": [guard["tool_name"]],
            "handled_guard_ids": [guard_id] if guard_id else [],
            "next_nodes": [agent_graph_name] if agent_graph_name else [],
            "actions": [f"{node_name}:guard_approved:{guard.get('tool_name')}"],
            "guard_rejection_feedback": "",
            "messages": [HumanMessage(content=(
                f"[Approval Granted] The action '{guard['tool_name']}' has been approved. "
                f"Please proceed and execute the '{guard['tool_name']}' tool call again "
                f"with the same arguments as before."
            ))],
        }
    else:
        feedback_text = ""
        raw = str(approval)
        if ":" in raw:
            feedback_text = raw.split(":", 1)[1].strip()

        result: dict[str, Any] = {
            "invocations": {graph_name: my_count + 1},
            "current_turn": my_count + 1,
            "handled_guard_ids": [guard_id] if guard_id else [],
            "next_nodes": [],
        }

        if feedback_text:
            logger.info(
                "Guard rejected with feedback for tool '%s': %s",
                guard.get("tool_name"), feedback_text[:120],
            )
            result["actions"] = [f"{node_name}:guard_rejected_with_feedback:{guard.get('tool_name')}"]
            result["guard_rejection_feedback"] = feedback_text
            result["messages"] = [
                AIMessage(
                    content=(
                        f"The action '{guard.get('tool_name')}' was not approved by the reviewer. "
                        f"Reviewer feedback: {feedback_text}"
                    ),
                    additional_kwargs={"agent": node_name},
                ),
                HumanMessage(
                    content=(
                        f"[Reviewer Feedback] I rejected the proposed action "
                        f"'{guard.get('tool_name')}'. Here is my feedback: {feedback_text}"
                    ),
                    additional_kwargs={"source": "reviewer_feedback"},
                ),
            ]
        else:
            logger.info("Guard rejected for tool '%s': %s", guard.get("tool_name"), approval_str)
            result["actions"] = [f"{node_name}:guard_rejected:{guard.get('tool_name')}"]
            result["guard_rejection_feedback"] = ""
            result["messages"] = [AIMessage(
                content=f"The action '{guard.get('tool_name')}' was not approved by the reviewer.",
                additional_kwargs={"agent": node_name},
            )]

    return result


def _handle_tool_failure_interrupt(
    guard: dict[str, Any],
    node_name: str,
    graph_name: str,
    my_count: int,
    interrupt: Any,
) -> dict[str, Any]:
    """Pause the graph for a permanent tool failure and route human guidance back.

    The human may respond with:
    - ``"retry"`` / ``"try again"``: re-dispatch the agent to try the tool again.
    - ``"skip"`` / ``"continue"``: mark the tool as approved (skip) and continue.
    - Anything else: treated as free-form guidance injected as a HumanMessage.
    """
    tool_name = guard.get("tool_name", "unknown")
    guard_id = guard.get("guard_id", "")
    agent_node = guard.get("node", "")

    logger.info(
        "Supervisor '%s' handling tool failure escalation for '%s' (agent '%s')",
        node_name, tool_name, agent_node,
    )

    human_response = interrupt(guard)
    response_str = str(human_response).strip().lower()
    agent_graph_name = normalize_node_name(agent_node)

    result: dict[str, Any] = {
        "invocations": {graph_name: my_count + 1},
        "current_turn": my_count + 1,
        "evaluation_status": "",
        "replan_context": "",
        "handled_guard_ids": [guard_id] if guard_id else [],
    }

    if response_str in ("skip", "continue", "ignore"):
        logger.info("Human chose to skip failed tool '%s'", tool_name)
        result["approved_guard_tools"] = [tool_name]
        result["next_nodes"] = [agent_graph_name] if agent_graph_name else []
        result["actions"] = [f"{node_name}:tool_failure_skipped:{tool_name}"]
        result["messages"] = [HumanMessage(content=(
            f"[Human Guidance] The tool '{tool_name}' has been skipped due to permanent failure. "
            f"Continue your task without using this tool — find an alternative approach."
        ))]
    elif response_str in ("retry", "try again"):
        logger.info("Human chose to retry failed tool '%s'", tool_name)
        result["next_nodes"] = [agent_graph_name] if agent_graph_name else []
        result["actions"] = [f"{node_name}:tool_failure_retry:{tool_name}"]
        result["messages"] = [HumanMessage(content=(
            f"[Human Guidance] Please retry the tool '{tool_name}'. "
            f"The underlying issue may have been resolved."
        ))]
    else:
        logger.info("Human provided guidance for failed tool '%s': %s", tool_name, response_str[:100])
        result["next_nodes"] = [agent_graph_name] if agent_graph_name else []
        result["actions"] = [f"{node_name}:tool_failure_guidance:{tool_name}"]
        result["messages"] = [HumanMessage(content=(
            f"[Human Guidance] Regarding the failed tool '{tool_name}': {human_response}"
        ))]

    return result


def request_gate_approval(
    synthesis: str,
    node_name: str,
    gate_cfg: dict[str, Any],
) -> str:
    """Call ``interrupt()`` to request human approval before finishing.

    Returns the human's decision string.
    """
    from langgraph.types import interrupt
    from app.features.approvals.approval_formatter import clip_for_review, format_gate_metadata

    channel = gate_cfg.get("notification_channel") or "approvals_page"
    channel_config: dict[str, str] = {}
    if channel == "slack":
        for key in ("slack_channel_id", "slack_bot_id"):
            val = gate_cfg.get(key)
            if val:
                channel_config[key] = val

    interrupt_data: dict[str, Any] = {
        "prompt": f"{node_name} is ready to finish — review the output",
        "content": clip_for_review(synthesis),
        "node": node_name,
        "type": "gate",
        "notification_channel": channel,
        "agent_name": node_name,
        "approval_metadata": format_gate_metadata(node_name),
        **channel_config,
    }
    op_role_id = gate_cfg.get("operational_role_id")
    if op_role_id:
        interrupt_data["operational_role_id"] = op_role_id
    logger.info("Gate interrupt for supervisor '%s'", node_name)
    return interrupt(interrupt_data)
