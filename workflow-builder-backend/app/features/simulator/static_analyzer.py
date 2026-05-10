"""Static Analysis Engine: validates workflow/agent configuration before execution.

Runs pre-flight checks on the graph structure and agent configuration:
- Tool schema match
- Constraint audit (prompt directives)
- Loop/cycle prevention
- Dead node detection
- Missing integration check
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class AnalysisIssue:
    """A single issue found during static analysis."""
    severity: str  # "error", "warning", "info"
    category: str
    message: str
    node_name: str = ""
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class StaticAnalysisResult:
    """Aggregated static analysis results."""
    issues: list[AnalysisIssue] = field(default_factory=list)
    passed: bool = True
    error_count: int = 0
    warning_count: int = 0
    info_count: int = 0

    def add_issue(self, issue: AnalysisIssue) -> None:
        self.issues.append(issue)
        if issue.severity == "error":
            self.error_count += 1
            self.passed = False
        elif issue.severity == "warning":
            self.warning_count += 1
        else:
            self.info_count += 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "info_count": self.info_count,
            "issues": [
                {
                    "severity": i.severity,
                    "category": i.category,
                    "message": i.message,
                    "node_name": i.node_name,
                    "details": i.details,
                }
                for i in self.issues
            ],
        }


_PROMPT_SECTION_KEYS = ("role", "task", "constraints", "structure", "examples")


def _structured_prompt_text(prompt: Any) -> str:
    """User-authored prompt text from structured ``prompt`` (UI / agent node config)."""
    if not isinstance(prompt, dict):
        return ""
    parts: list[str] = []
    for key in _PROMPT_SECTION_KEYS:
        raw = prompt.get(key)
        if raw is None:
            continue
        chunk = str(raw).strip()
        if chunk:
            parts.append(chunk)
    return "\n\n".join(parts)


def _effective_prompt_text_for_audit(config: dict[str, Any]) -> str:
    """Prompt material the app uses: structured ``prompt`` first, else legacy ``system_prompt``."""
    structured = _structured_prompt_text(config.get("prompt"))
    if structured:
        return structured
    legacy = config.get("system_prompt", "") or ""
    if isinstance(legacy, str):
        return legacy.strip()
    return str(legacy).strip() if legacy else ""


def _llm_model_configured(llm_config: Any) -> bool:
    """True when an explicit model or a saved ``llm_configs`` row reference is present."""
    if not isinstance(llm_config, dict):
        return False
    if llm_config.get("config_id"):
        return True
    if str(llm_config.get("name") or llm_config.get("model_name") or "").strip():
        return True
    ref = llm_config.get("llm")
    if isinstance(ref, dict) and str(ref.get("name") or ref.get("model_name") or "").strip():
        return True
    return False


def _check_cycles(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[AnalysisIssue]:
    """Detect cycles in the workflow graph that could cause infinite loops."""
    issues: list[AnalysisIssue] = []

    adjacency: dict[str, list[str]] = {}
    node_names = {n.get("id", ""): n.get("config", {}).get("node_name", n.get("id", "")) for n in nodes}

    for edge in edges:
        src = edge.get("source", "")
        tgt = edge.get("target", "")
        adjacency.setdefault(src, []).append(tgt)

    visited: set[str] = set()
    rec_stack: set[str] = set()
    cycles: list[list[str]] = []

    def dfs(node: str, path: list[str]) -> None:
        visited.add(node)
        rec_stack.add(node)
        path.append(node)

        for neighbor in adjacency.get(node, []):
            if neighbor not in visited:
                dfs(neighbor, path)
            elif neighbor in rec_stack:
                cycle_start = path.index(neighbor)
                cycle = path[cycle_start:] + [neighbor]
                cycles.append(cycle)

        path.pop()
        rec_stack.discard(node)

    for node_id in node_names:
        if node_id not in visited:
            dfs(node_id, [])

    for cycle in cycles:
        cycle_names = [node_names.get(n, n) for n in cycle]
        issues.append(AnalysisIssue(
            severity="warning",
            category="loop_prevention",
            message=f"Potential cycle detected: {' -> '.join(cycle_names)}. This may cause high-cost infinite loops.",
            details={"cycle_nodes": cycle_names},
        ))

    return issues


def _check_dead_nodes(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[AnalysisIssue]:
    """Find nodes unreachable from START."""
    issues: list[AnalysisIssue] = []

    node_ids = {n.get("id", "") for n in nodes}
    node_names = {n.get("id", ""): n.get("config", {}).get("node_name", n.get("id", "")) for n in nodes}

    adjacency: dict[str, list[str]] = {}
    for edge in edges:
        src = edge.get("source", "")
        tgt = edge.get("target", "")
        adjacency.setdefault(src, []).append(tgt)

    reachable: set[str] = set()
    queue: deque[str] = deque()

    for edge in edges:
        if edge.get("source") == "__start__" or edge.get("source") == "START":
            target = edge.get("target", "")
            if target:
                queue.append(target)
                reachable.add(target)

    while queue:
        current = queue.popleft()
        for neighbor in adjacency.get(current, []):
            if neighbor not in reachable and neighbor not in ("__end__", "END"):
                reachable.add(neighbor)
                queue.append(neighbor)

    for node_id in node_ids:
        if node_id not in reachable and node_id not in ("__start__", "__end__", "START", "END"):
            name = node_names.get(node_id, node_id)
            issues.append(AnalysisIssue(
                severity="warning",
                category="dead_node",
                message=f"Node '{name}' is unreachable from START and will never execute.",
                node_name=name,
                details={"node_id": node_id},
            ))

    return issues


def _check_tool_bindings(nodes: list[dict[str, Any]]) -> list[AnalysisIssue]:
    """Check that agent nodes have tools configured."""
    issues: list[AnalysisIssue] = []

    for node in nodes:
        node_type = node.get("node_type", "")
        config = node.get("config", {}) or {}
        name = config.get("node_name", node.get("id", "unknown"))

        if node_type != "agent":
            continue

        skills = config.get("skills", [])
        if not skills:
            issues.append(AnalysisIssue(
                severity="info",
                category="tool_binding",
                message=f"Agent '{name}' has no tools assigned. It will only generate text responses.",
                node_name=name,
            ))

    return issues


def _check_prompt_directives(nodes: list[dict[str, Any]]) -> list[AnalysisIssue]:
    """Audit agent prompts for common missing directives."""
    issues: list[AnalysisIssue] = []

    for node in nodes:
        node_type = node.get("node_type", "")
        config = node.get("config", {}) or {}
        name = config.get("node_name", node.get("id", "unknown"))

        if node_type != "agent":
            continue

        prompt = _effective_prompt_text_for_audit(config)
        if not prompt:
            issues.append(AnalysisIssue(
                severity="warning",
                category="constraint_audit",
                message=f"Agent '{name}' has no system prompt configured.",
                node_name=name,
            ))
            continue

        if len(prompt) < 50:
            issues.append(AnalysisIssue(
                severity="info",
                category="constraint_audit",
                message=f"Agent '{name}' has a very short system prompt ({len(prompt)} chars). Consider adding more context.",
                node_name=name,
            ))

    return issues


def _check_missing_integrations(
    nodes: list[dict[str, Any]],
    available_tools: list[dict[str, Any]] | None = None,
) -> list[AnalysisIssue]:
    """Check for tools referenced in nodes but not connected."""
    issues: list[AnalysisIssue] = []

    if not available_tools:
        return issues

    available_ids = {str(t.get("id", "")) for t in available_tools}

    for node in nodes:
        config = node.get("config", {}) or {}
        name = config.get("node_name", node.get("id", "unknown"))
        skills = config.get("skills", [])

        for skill in skills:
            skill_id = str(skill.get("id", skill) if isinstance(skill, dict) else skill)
            if skill_id and skill_id not in available_ids:
                issues.append(AnalysisIssue(
                    severity="error",
                    category="missing_integration",
                    message=f"Agent '{name}' references tool '{skill_id}' which is not available.",
                    node_name=name,
                    details={"tool_id": skill_id},
                ))

    return issues


def _check_llm_config(nodes: list[dict[str, Any]]) -> list[AnalysisIssue]:
    """Check that agent nodes have LLM models configured."""
    issues: list[AnalysisIssue] = []

    for node in nodes:
        node_type = node.get("node_type", "")
        config = node.get("config", {}) or {}
        name = config.get("node_name", node.get("id", "unknown"))

        if node_type != "agent":
            continue

        llm_config = config.get("llm_config", {}) or {}
        if not _llm_model_configured(llm_config):
            issues.append(AnalysisIssue(
                severity="warning",
                category="llm_config",
                message=f"Agent '{name}' has no LLM model configured. It will use the system default.",
                node_name=name,
            ))

    return issues


async def analyze_workflow(
    manifest: dict[str, Any],
    available_tools: list[dict[str, Any]] | None = None,
) -> StaticAnalysisResult:
    """Run full static analysis on a workflow manifest.

    Args:
        manifest: The workflow manifest from get_manifest()
        available_tools: List of available tool configs from the DB

    Returns:
        StaticAnalysisResult with all issues found
    """
    result = StaticAnalysisResult()
    nodes = manifest.get("nodes", [])
    edges = manifest.get("edges", [])

    if not nodes:
        result.add_issue(AnalysisIssue(
            severity="error",
            category="structure",
            message="Workflow has no nodes defined.",
        ))
        return result

    if not edges:
        result.add_issue(AnalysisIssue(
            severity="error",
            category="structure",
            message="Workflow has no edges defined. Nodes are not connected.",
        ))
        return result

    for issue in _check_cycles(nodes, edges):
        result.add_issue(issue)

    for issue in _check_dead_nodes(nodes, edges):
        result.add_issue(issue)

    for issue in _check_tool_bindings(nodes):
        result.add_issue(issue)

    for issue in _check_prompt_directives(nodes):
        result.add_issue(issue)

    for issue in _check_missing_integrations(nodes, available_tools):
        result.add_issue(issue)

    for issue in _check_llm_config(nodes):
        result.add_issue(issue)

    return result


async def analyze_agent(
    agent_config: dict[str, Any],
    available_tools: list[dict[str, Any]] | None = None,
) -> StaticAnalysisResult:
    """Run static analysis on a standalone agent configuration.

    Args:
        agent_config: The agent's config dict from the DB
        available_tools: List of available tool configs from the DB

    Returns:
        StaticAnalysisResult with all issues found
    """
    result = StaticAnalysisResult()
    agent_name = agent_config.get("name", "unnamed")

    prompt = _effective_prompt_text_for_audit(agent_config)
    if not prompt:
        result.add_issue(AnalysisIssue(
            severity="warning",
            category="constraint_audit",
            message=f"Agent '{agent_name}' has no system prompt configured.",
            node_name=agent_name,
        ))
    elif len(prompt) < 50:
        result.add_issue(AnalysisIssue(
            severity="info",
            category="constraint_audit",
            message=f"Agent '{agent_name}' has a very short system prompt ({len(prompt)} chars).",
            node_name=agent_name,
        ))

    llm_config = agent_config.get("llm_config", {}) or {}
    if not _llm_model_configured(llm_config):
        result.add_issue(AnalysisIssue(
            severity="warning",
            category="llm_config",
            message=f"Agent '{agent_name}' has no LLM model configured.",
            node_name=agent_name,
        ))

    skills = agent_config.get("skills", [])
    if not skills:
        result.add_issue(AnalysisIssue(
            severity="info",
            category="tool_binding",
            message=f"Agent '{agent_name}' has no tools assigned.",
            node_name=agent_name,
        ))
    elif available_tools:
        available_ids = {str(t.get("id", "")) for t in available_tools}
        for skill in skills:
            skill_id = str(skill.get("id", skill) if isinstance(skill, dict) else skill)
            if skill_id and skill_id not in available_ids:
                result.add_issue(AnalysisIssue(
                    severity="error",
                    category="missing_integration",
                    message=f"Agent '{agent_name}' references tool '{skill_id}' which is not available.",
                    node_name=agent_name,
                    details={"tool_id": skill_id},
                ))

    return result
