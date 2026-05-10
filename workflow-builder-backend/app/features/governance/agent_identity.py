"""Agent identity management for governed workflow nodes.

Creates ``AgentIdentity`` instances per workflow node so that each agent
has declared capabilities used for policy-based tool access control.
Falls back to a lightweight dataclass when the ``agentmesh`` package is
not installed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

_AGENTMESH_AVAILABLE = False
try:
    from agentmesh import AgentIdentity as _MeshIdentity
    _AGENTMESH_AVAILABLE = True
except ImportError:
    _MeshIdentity = None


@dataclass(frozen=True)
class GovernedAgentIdentity:
    """Lightweight identity attached to every workflow agent node."""

    agent_id: str
    agent_name: str
    workflow_id: str
    node_type: str
    capabilities: tuple[str, ...] = ()
    sponsor: str = ""
    mesh_identity: Any = field(default=None, repr=False)


def _derive_capabilities(
    node_type: str,
    tool_names: list[str],
    config: dict[str, Any],
) -> list[str]:
    """Derive capability strings from node config and tool assignments."""
    caps: list[str] = []

    if node_type == "agent":
        caps.append("execute:tools")
        caps.append("read:data")
    elif node_type == "supervisor":
        caps.append("orchestrate:agents")
        caps.append("read:data")
        caps.append("write:plans")
    elif node_type == "rag":
        caps.append("read:data")
        caps.append("query:rag_store")
    elif node_type == "human":
        caps.append("interact:user")

    for tool_name in tool_names:
        caps.append(f"tool:{tool_name}")

    if config.get("rag_config"):
        caps.append("query:rag_store")

    return caps


def build_agent_identity(
    node_name: str,
    node_id: str,
    node_type: str,
    workflow_id: str,
    tool_names: list[str],
    config: dict[str, Any],
) -> GovernedAgentIdentity:
    """Build a governed identity for a workflow node.

    When ``agentmesh`` is available, also creates a mesh-level identity
    for zero-trust inter-agent communication.
    """
    capabilities = _derive_capabilities(node_type, tool_names, config)
    agent_id = f"{workflow_id}::{node_id}::{node_name}"

    mesh_identity = None
    if _AGENTMESH_AVAILABLE and _MeshIdentity is not None:
        try:
            mesh_identity = _MeshIdentity.create(
                name=node_name,
                sponsor=f"workflow:{workflow_id}",
                capabilities=capabilities,
            )
        except Exception as exc:
            logger.debug("AgentMesh identity creation skipped: %s", exc)

    identity = GovernedAgentIdentity(
        agent_id=agent_id,
        agent_name=node_name,
        workflow_id=workflow_id,
        node_type=node_type,
        capabilities=tuple(capabilities),
        sponsor=f"workflow:{workflow_id}",
        mesh_identity=mesh_identity,
    )
    logger.debug(
        "Governed identity created for '%s': caps=%s", node_name, capabilities,
    )
    return identity
