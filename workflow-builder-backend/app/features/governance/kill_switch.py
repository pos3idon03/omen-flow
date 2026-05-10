"""Kill-switch and execution-ring resource limits.

Provides a registry of active workflow executions and the ability to
force-terminate them.  Integrates with ``agentmesh-runtime`` execution
rings when available; otherwise uses a simple in-memory set.

Resource limits (max tool rounds, max execution time) are enforced via
the ``check_limits`` function called from the agent loop.
"""

from __future__ import annotations

import os
import time
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

_killed_workflows: set[str] = set()

_active_executions: dict[str, dict[str, Any]] = {}

_RUNTIME_AVAILABLE = False
try:
    from agentmesh.runtime import ExecutionRing
    _RUNTIME_AVAILABLE = True
except ImportError:
    ExecutionRing = None  # type: ignore[assignment,misc]

_MAX_TOOL_ROUNDS = int(os.getenv("GOVERNANCE_MAX_TOOL_ROUNDS", "30"))
_MAX_EXECUTION_SECONDS = int(os.getenv("GOVERNANCE_MAX_EXECUTION_SECONDS", "600"))


def register_execution(workflow_id: str, thread_id: str) -> None:
    """Register a workflow execution as active."""
    _active_executions[workflow_id] = {
        "thread_id": thread_id,
        "started_at": time.monotonic(),
        "tool_rounds": 0,
    }
    logger.debug("Execution registered: workflow=%s thread=%s", workflow_id, thread_id)


def unregister_execution(workflow_id: str) -> None:
    """Remove an execution from the active set."""
    _active_executions.pop(workflow_id, None)
    _killed_workflows.discard(workflow_id)


def increment_tool_round(workflow_id: str) -> int:
    """Increment and return the tool round counter for a workflow."""
    entry = _active_executions.get(workflow_id)
    if entry is None:
        return 0
    entry["tool_rounds"] = entry.get("tool_rounds", 0) + 1
    return entry["tool_rounds"]


def kill_workflow(workflow_id: str, reason: str = "") -> bool:
    """Mark a workflow for immediate termination.

    Returns True if the workflow was found in the active set.
    """
    _killed_workflows.add(workflow_id)
    found = workflow_id in _active_executions
    logger.warning(
        "Kill switch activated for workflow '%s': %s (active=%s)",
        workflow_id, reason or "manual", found,
    )
    return found


def is_killed(workflow_id: str) -> bool:
    """Check whether a workflow has been killed."""
    return workflow_id in _killed_workflows


def check_limits(workflow_id: str) -> tuple[bool, str]:
    """Check execution limits. Returns ``(within_limits, reason)``."""
    if workflow_id in _killed_workflows:
        return False, "workflow terminated via kill switch"

    entry = _active_executions.get(workflow_id)
    if entry is None:
        return True, "ok"

    tool_rounds = entry.get("tool_rounds", 0)
    if tool_rounds > _MAX_TOOL_ROUNDS:
        return False, f"exceeded max tool rounds ({tool_rounds}/{_MAX_TOOL_ROUNDS})"

    elapsed = time.monotonic() - entry.get("started_at", time.monotonic())
    if elapsed > _MAX_EXECUTION_SECONDS:
        return False, f"exceeded max execution time ({elapsed:.0f}s/{_MAX_EXECUTION_SECONDS}s)"

    return True, "ok"


def get_active_executions() -> list[dict[str, Any]]:
    """Return a snapshot of all active executions."""
    result = []
    now = time.monotonic()
    for wid, entry in _active_executions.items():
        elapsed = now - entry.get("started_at", now)
        result.append({
            "workflow_id": wid,
            "thread_id": entry.get("thread_id", ""),
            "tool_rounds": entry.get("tool_rounds", 0),
            "elapsed_seconds": round(elapsed, 1),
            "killed": wid in _killed_workflows,
        })
    return result
