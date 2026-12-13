"""The question a reviewer is asked before a supervisor finishes."""

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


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
    from app.features.workflow.pause_gate import guard_channel

    channel = guard_channel(gate_cfg.get("notification_channel"))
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
