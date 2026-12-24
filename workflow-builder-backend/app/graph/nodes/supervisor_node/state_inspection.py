"""State-inspection helpers for supervisor routing decisions."""

from typing import Any

from app.graph.nodes.node_utils import normalize_node_name, own_tool_results
from app.graph.state import WorkflowState
from app.utils.agent_summary import truncate_preserving_links
from app.utils.errors import is_refused
from app.utils.semantic_failure import detect_semantic_failure
from app.utils.tool_outcome import judge_was_not_content, why_not_again


def build_iteration_status(
    iteration: int,
    max_iterations: int,
    state: WorkflowState,
) -> str:
    """Build a compact status message from agent feedback and actions.

    One line per agent with status, summary snippet, and tools used.
    Appends a short context hint when the latest action is human input
    or an agent failure.
    """
    feedback: dict[str, dict] = state.get("agent_feedback", {})
    if feedback:
        fb_lines: list[str] = []
        for agent_name, fb in feedback.items():
            fb_status = fb.get("status", "unknown").upper()
            summary = truncate_preserving_links(fb.get("result_summary", ""))
            tools = ", ".join(fb.get("tools_used", [])) or "none"
            err = fb.get("error_detail", "")

            if fb_status == "SUCCESS" and summary:
                refusal = detect_semantic_failure(fb.get("result_summary", ""))
                if refusal:
                    fb_status = "SEMANTIC_FAILURE"

            if fb.get("task_satisfied") is False:
                fb_status = "TASK_UNSATISFIED"
            if fb.get("outcome_unknown"):
                fb_status = "OUTCOME_UNKNOWN (it may be done: do not start it again, somebody has to check first)"

            line = f"{agent_name}: {fb_status}"
            if fb.get("continuation_needed"):
                next_hint = fb.get("next_step_hint", "")
                line += " [CONTINUATION NEEDED]"
                if next_hint:
                    line += f" hint={next_hint}"
            if summary:
                line += f' "{summary}"'
            if err:
                line += f" error={err}"
            thin = judge_was_not_content(fb)
            if thin:
                line += f" The judge was not content: {thin}"
            if thin or (fb.get("status") == "failure" and not fb.get("outcome_unknown")):
                line += f" {why_not_again(fb, own_tool_results(state.get('messages') or [], agent_name))}".rstrip()
            line += f" | tools: {tools}"
            fb_lines.append(line)
        feedback_block = "\n".join(fb_lines)
    else:
        actions = state.get("actions", [])
        status_lines = [a for a in actions if ":success" in a or ":failure" in a]
        feedback_block = "; ".join(status_lines[-10:]) if status_lines else "none yet"

    actions = state.get("actions", [])
    latest_action = actions[-1] if actions else ""
    hint = ""
    if ":human_input" in latest_action:
        hint = "\nUser just responded — proceed with gathered info, do not re-ask."
    elif ":failure" in latest_action and not _must_not_begin_again(latest_action, feedback):
        hint = "\nAgent(s) failed — retry or clarify, do not finish."

    return (
        f"[Turn {iteration + 1}/{max_iterations}]\n"
        f"{feedback_block}\n"
        f"Last: {latest_action}"
        f"{hint}"
    )


def _must_not_begin_again(action: str, feedback: dict[str, dict]) -> bool:
    """Whether the agent of this action may have done something of which nobody knows, or the provider refused its request.
    The action has its shown name."""
    agent = normalize_node_name(action.split(":failure")[0])
    return any(
        fb.get("outcome_unknown") or is_refused(fb.get("result_summary") or "")
        for name, fb in feedback.items() if normalize_node_name(name) == agent
    )


def has_new_human_input(state: WorkflowState) -> bool:
    """Return True if human input arrived after the last agent completion.

    Walks ``state["actions"]`` in reverse.  If a ``human_input`` action
    is found before any agent ``success`` or ``failure`` action, there
    is fresh user input that may warrant re-delegation.
    """
    for action in reversed(state.get("actions", [])):
        if ":human_input" in action:
            return True
        if ":success" in action or ":failure" in action:
            return False
    return False


def all_agents_failed(state: WorkflowState) -> bool:
    """True when at least one agent reported failure and none succeeded."""
    actions = state.get("actions", [])
    has_failure = any(":failure" in a for a in actions)
    has_success = any(":success" in a for a in actions)
    return has_failure and not has_success


def clarification_loop_count(state: WorkflowState) -> int:
    """Count consecutive clarifier round-trips with no agent work in between.

    Walks actions in reverse counting ``human_input`` entries until an
    agent ``:success`` or ``:failure`` action (or the beginning) is reached.
    """
    count = 0
    for action in reversed(state.get("actions", [])):
        if ":human_input" in action:
            count += 1
        elif ":success" in action or ":failure" in action:
            break
    return count


def get_failed_agents(state: WorkflowState) -> set[str]:
    """Return graph-safe agent names whose most recent action was a failure.

    Walks *all* actions so that an agent that failed first but later
    succeeded is correctly excluded.
    """
    last_status: dict[str, str] = {}
    for action in state.get("actions", []):
        parts = action.split(":", 1)
        if len(parts) == 2:
            agent_name, status_part = parts
            last_status[agent_name] = status_part
    return {a for a, s in last_status.items() if s.startswith("failure")}


def get_continuing_agents(state: WorkflowState) -> set[str]:
    """Return agent names whose feedback has ``continuation_needed=True``."""
    feedback = state.get("agent_feedback", {})
    if not isinstance(feedback, dict):
        return set()
    return {
        name
        for name, fb in feedback.items()
        if isinstance(fb, dict) and fb.get("continuation_needed")
    }


def get_unsatisfied_agents(state: WorkflowState) -> set[str]:
    """Return agent names whose task-validation judge marked as unsatisfied."""
    feedback = state.get("agent_feedback", {})
    if not isinstance(feedback, dict):
        return set()
    return {
        name
        for name, fb in feedback.items()
        if isinstance(fb, dict) and fb.get("task_satisfied") is False
    }


def should_force_finish(
    valid_nodes: list[str],
    invocations: dict[str, int],
    input_node_names: set[str],
    state: WorkflowState,
) -> bool:
    """Decide whether to force finish to prevent re-delegation loops.

    Returns True only when *all* proposed nodes already ran successfully,
    *none* of them are human/input nodes, there is no fresh human input,
    and no agent has signalled ``continuation_needed`` or been marked as
    task-unsatisfied.  Agents whose last action was a failure, that
    require continuation, or whose output was judged unsatisfied are exempt.
    """
    failed = get_failed_agents(state)
    continuing = get_continuing_agents(state)
    unsatisfied = get_unsatisfied_agents(state)
    already_ran_ok = all(
        invocations.get(n, 0) > 0
        and n not in failed
        and n not in continuing
        and n not in unsatisfied
        for n in valid_nodes
    )
    targets_input_node = any(n in input_node_names for n in valid_nodes)
    return (
        already_ran_ok
        and not targets_input_node
        and not has_new_human_input(state)
    )
