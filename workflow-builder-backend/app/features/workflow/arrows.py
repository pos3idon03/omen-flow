"""Which arrows may leave a node: the rules for drawing one, and for building a stored or imported workflow."""

from typing import Any

APPROVED, REJECTED = "approved", "rejected"
ANSWERS = (APPROVED, REJECTED)  # the conditions of the arrows of an Approval
ONE_ARROW_TYPES = frozenset({"start", "agent", "transformer"})


def has_supervisor(nodes: list[dict[str, Any]]) -> bool:
    """Whether this is a workflow of the old kind, whose supervisor chooses among the arrows of its agents."""
    return any(node["node_type"] == "supervisor" for node in nodes)


def problem_with(node: dict[str, Any], arrows: list[dict[str, Any]]) -> str:
    """What is wrong with these arrows, all that leave ``node``. Empty when they are fine."""
    name, node_type = node.get("name") or node["node_type"], node["node_type"]
    if node_type in ONE_ARROW_TYPES and len(arrows) > 1:
        return f"'{name}' leads to one next step only. To choose between several steps, connect it to a Decision node."
    if node_type == "human":
        conditions = [arrow.get("condition") or None for arrow in arrows]
        if any(condition not in (None, *ANSWERS) for condition in conditions):
            return f"'{name}': an arrow of an Approval is for 'approved', for 'rejected', or for every answer."
        if len(set(conditions)) < len(conditions) or (None in conditions and len(conditions) > 1):
            return f"'{name}' needs either one arrow for every answer, or one arrow for 'approved' and one for 'rejected'."
    return ""
