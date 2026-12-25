"""Immutable audit trail backed by MerkleAuditChain (when available).

Falls back to a local JSON-lines log file when the ``agentmesh``
governance audit module is not installed.  Integrates with the existing
``activity_manager`` event logging by providing a ``record_*`` API that
can be called alongside standard events.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

_MERKLE_AVAILABLE = False
_audit_chain: Any = None

try:
    from agentmesh.governance.audit import MerkleAuditChain, AuditEntry
    _MERKLE_AVAILABLE = True
except ImportError:
    MerkleAuditChain = None  # type: ignore[assignment,misc]
    AuditEntry = None  # type: ignore[assignment,misc]

_AUDIT_LOG_PATH = Path(
    os.getenv("GOVERNANCE_AUDIT_LOG_PATH", "/app/data/governance-audit.jsonl")
)


def _init_chain() -> Any | None:
    """Lazily initialise the MerkleAuditChain singleton."""
    global _audit_chain
    if _audit_chain is not None:
        return _audit_chain
    if _MERKLE_AVAILABLE and MerkleAuditChain is not None:
        try:
            _audit_chain = MerkleAuditChain()
            logger.info("MerkleAuditChain initialised")
        except Exception as exc:
            logger.warning("MerkleAuditChain init failed — using JSONL fallback: %s", exc)
    return _audit_chain


def _build_entry(
    event_type: str,
    agent_id: str,
    action: str,
    outcome: str,
    *,
    policy_decision: str = "",
    matched_rule: str = "",
    trace_id: Optional[str] = None,
    session_id: Optional[str] = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "event_type": event_type,
        "agent_did": agent_id,
        "action": action,
        "outcome": outcome,
        "policy_decision": policy_decision,
        "matched_rule": matched_rule,
        "trace_id": trace_id or "",
        "session_id": session_id or "",
        "data": data or {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _persist_jsonl(entry: dict[str, Any]) -> None:
    """Append an entry to the local JSONL audit log."""
    try:
        _AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _AUDIT_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
    except OSError as exc:
        logger.warning("Failed to write audit log entry: %s", exc)


async def record_tool_invocation(
    tool_name: str,
    tool_args: dict[str, Any],
    agent_id: str,
    outcome: str,
    *,
    policy_decision: str = "",
    trace_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> None:
    """Record an immutable audit entry for a tool invocation."""
    entry = _build_entry(
        event_type="tool.invoked",
        agent_id=agent_id,
        action=tool_name,
        outcome=outcome,
        policy_decision=policy_decision,
        trace_id=trace_id,
        session_id=session_id,
        data={"args_keys": list(tool_args.keys())},
    )

    chain = _init_chain()
    if chain is not None and AuditEntry is not None:
        try:
            chain.add_entry(AuditEntry(**entry))
        except Exception as exc:
            logger.debug("MerkleAuditChain add_entry failed: %s", exc)

    _persist_jsonl(entry)


async def record_app_action(user_id: str, toolkit: str, action: str, outcome: str, log_id: str) -> None:
    """Who used which action of a connected app, with the account of whom. ``log_id`` finds it in the logs of Composio.

    Never what was read or written there.
    """
    entry = _build_entry(
        event_type="app.action", agent_id=user_id, action=action, outcome=outcome,
        data={"toolkit": toolkit, "account": "personal", "log_id": log_id},
    )
    chain = _init_chain()
    if chain is not None and AuditEntry is not None:
        try:
            chain.add_entry(AuditEntry(**entry))
        except Exception as exc:
            logger.debug("MerkleAuditChain add_entry failed: %s", exc)
    _persist_jsonl(entry)


async def record_policy_decision(
    tool_name: str,
    agent_id: str,
    allowed: bool,
    reason: str,
    *,
    trace_id: Optional[str] = None,
) -> None:
    """Record a governance policy evaluation result."""
    entry = _build_entry(
        event_type="policy.evaluated",
        agent_id=agent_id,
        action=tool_name,
        outcome="allowed" if allowed else "denied",
        policy_decision=reason,
        trace_id=trace_id,
    )

    chain = _init_chain()
    if chain is not None and AuditEntry is not None:
        try:
            chain.add_entry(AuditEntry(**entry))
        except Exception as exc:
            logger.debug("MerkleAuditChain add_entry failed: %s", exc)

    _persist_jsonl(entry)


async def record_validation_result(
    agent_id: str,
    task_satisfied: bool,
    reason: str,
    *,
    trace_id: Optional[str] = None,
) -> None:
    """Record an agent task-validation result."""
    entry = _build_entry(
        event_type="validation.completed",
        agent_id=agent_id,
        action="task_validation",
        outcome="passed" if task_satisfied else "failed",
        policy_decision=reason[:200],
        trace_id=trace_id,
    )

    chain = _init_chain()
    if chain is not None and AuditEntry is not None:
        try:
            chain.add_entry(AuditEntry(**entry))
        except Exception as exc:
            logger.debug("MerkleAuditChain add_entry failed: %s", exc)

    _persist_jsonl(entry)


def get_audit_chain_hash() -> str | None:
    """Return the current Merkle root hash (or None if unavailable)."""
    chain = _init_chain()
    if chain is not None and hasattr(chain, "root_hash"):
        try:
            return chain.root_hash()
        except Exception:
            pass
    return None
