"""WorkflowState management: turn tracking and state transitions."""

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


def create_initial_state(max_iterations: int = 20) -> dict[str, Any]:
    """Create the initial state dict for a workflow execution."""
    return {
        "messages": [],
        "query_parts": {},
        "max_iterations": max_iterations,
        "invocations": {},
        "actions": [],
        "current_turn": 0,
    }


def add_turn_round(state: dict[str, Any], turn_data: dict[str, Any]) -> dict[str, Any]:
    """Append a new interaction turn to the state and increment the turn counter."""
    state["messages"].append(turn_data)
    state["current_turn"] = state.get("current_turn", 0) + 1
    return state


def record_invocation(state: dict[str, Any], node_name: str) -> dict[str, Any]:
    """Increment the invocation counter for a given node."""
    invocations = state.get("invocations", {})
    invocations[node_name] = invocations.get(node_name, 0) + 1
    state["invocations"] = invocations
    return state


def record_action(state: dict[str, Any], action: str) -> dict[str, Any]:
    """Append an action to the actions log."""
    state.setdefault("actions", []).append(action)
    return state


def has_reached_max_iterations(state: dict[str, Any]) -> bool:
    """Check if the current turn has reached the max iterations limit."""
    return state.get("current_turn", 0) >= state.get("max_iterations", 20)
