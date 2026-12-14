"""Governance kernel lifecycle and runtime policy evaluation.

Boots the ``StatelessKernel`` once at application startup (via lifespan)
and exposes ``evaluate_action`` for use in the tool-execution hot path.

The service respects the ``GOVERNANCE_ENABLED`` env var — when disabled,
``evaluate_action`` is a pass-through (zero overhead).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import yaml

from app.utils.logger import get_logger

logger = get_logger(__name__)

_GOVERNANCE_ENABLED: bool = False
_kernel: Any = None
_policy_rules: list[dict[str, Any]] = []
_default_action: str = "allow"


class PolicyDenied(Exception):
    """Raised when the governance policy denies a tool action."""

    def __init__(self, tool_name: str, agent_id: str, reason: str) -> None:
        self.tool_name = tool_name
        self.agent_id = agent_id
        self.reason = reason
        super().__init__(reason)


def _load_policy(policy_path: str | None = None) -> tuple[str, list[dict[str, Any]]]:
    """Load governance policy rules from YAML.

    Returns ``(default_action, rules)`` — when the file is absent or
    governance is disabled, returns ``("allow", [])``.
    """
    path = policy_path or os.getenv(
        "GOVERNANCE_POLICY_PATH",
        str(Path(__file__).resolve().parents[3] / "governance-policy.yaml"),
    )
    resolved = Path(path)
    if not resolved.is_file():
        logger.info("No governance policy file at %s — defaulting to allow-all", resolved)
        return "allow", []

    data = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        logger.warning("Governance policy file is not a mapping — defaulting to allow-all")
        return "allow", []

    default_action = data.get("default_action", "allow")
    rules = data.get("rules", [])
    if not isinstance(rules, list):
        rules = []
    logger.info(
        "Governance policy loaded: default_action=%s, %d rule(s)",
        default_action, len(rules),
    )
    return default_action, rules


async def boot_governance() -> None:
    """Initialise the governance kernel (called from app lifespan)."""
    global _GOVERNANCE_ENABLED, _kernel, _policy_rules, _default_action

    enabled_env = os.getenv("GOVERNANCE_ENABLED", "false")
    _GOVERNANCE_ENABLED = enabled_env.lower() in ("true", "1", "yes")

    if not _GOVERNANCE_ENABLED:
        logger.info("Agent governance is DISABLED (set GOVERNANCE_ENABLED=true to activate)")
        return

    try:
        from agent_os import StatelessKernel
        _kernel = StatelessKernel()
        logger.info("Agent OS StatelessKernel booted")
    except ImportError:
        logger.warning(
            "agent-os-kernel not installed — governance kernel unavailable; "
            "falling back to local policy evaluation only"
        )
        _kernel = None

    _default_action, _policy_rules = _load_policy()
    logger.info("Agent governance is ENABLED")


async def shutdown_governance() -> None:
    """Tear down governance resources (called from app lifespan)."""
    global _kernel
    _kernel = None
    logger.info("Governance kernel shut down")


def is_governance_enabled() -> bool:
    return _GOVERNANCE_ENABLED


def _evaluate_local_policy(
    tool_name: str,
    agent_id: str,
    capabilities: list[str] | None = None,
) -> tuple[bool, str]:
    """Evaluate the YAML-based policy rules locally.

    Returns ``(allowed, reason)``.
    """
    capabilities = capabilities or []

    for rule in _policy_rules:
        action = rule.get("action", "allow")
        tools = rule.get("tools", [])
        required_caps = rule.get("requires_capabilities", [])
        agents = rule.get("agents", [])

        if tools and tool_name not in tools and "*" not in tools:
            continue

        if agents and agent_id not in agents and "*" not in agents:
            continue

        if required_caps:
            tool_cap = f"tool:{tool_name}"
            has_caps = any(
                cap in capabilities for cap in required_caps
            ) or tool_cap in capabilities
            if not has_caps and action == "deny":
                return False, (
                    f"Policy rule requires capabilities {required_caps} "
                    f"for tool '{tool_name}' — agent '{agent_id}' lacks them"
                )
            if has_caps and action == "allow":
                return True, "capability match"
            if has_caps:
                continue  # what is denied without them is not denied to this agent

        if action == "deny":
            return False, rule.get("reason", f"Denied by policy for tool '{tool_name}'")
        if action == "allow":
            return True, "allowed by explicit rule"

    if _default_action == "deny":
        return False, f"Default-deny policy — no rule allows tool '{tool_name}'"
    return True, "default-allow"


async def evaluate_action(
    tool_name: str,
    tool_args: dict[str, Any],
    agent_id: str,
    *,
    capabilities: list[str] | None = None,
    trace_id: Optional[str] = None,
) -> tuple[bool, str]:
    """Evaluate whether a tool action is permitted by governance policy.

    Returns ``(allowed, reason)``.  When governance is disabled this is
    always ``(True, "governance_disabled")``.
    """
    if not _GOVERNANCE_ENABLED:
        return True, "governance_disabled"

    if _kernel is not None:
        try:
            from agent_os import ExecutionContext
            ctx = ExecutionContext(
                agent_id=agent_id,
                policies=capabilities or [],
            )
            result = await _kernel.execute(
                action=tool_name,
                params=tool_args,
                context=ctx,
            )
            if not result.success:
                return False, f"Kernel denied: {getattr(result, 'error', 'policy violation')}"
            return True, "kernel_allowed"
        except Exception as exc:
            logger.warning(
                "Governance kernel evaluation failed for tool '%s' — "
                "falling back to local policy: %s",
                tool_name, exc,
            )

    return _evaluate_local_policy(tool_name, agent_id, capabilities)
