"""Core WorkflowManager: orchestrates CRUD through the DAL layer."""

import uuid
from datetime import datetime, timezone
from typing import Any

from app.dal import workflow_dal, node_dal, edge_dal
from app.models.nodes import USER_CREATABLE_TYPES
from app.utils.errors import (
    WorkflowNotFoundError,
    NodeNotFoundError,
    EdgeNotFoundError,
    InvalidNodeConfigError,
    InvalidEdgeError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def create_workflow(name: str, description: str = "") -> dict[str, Any]:
    data = {
        "id": str(uuid.uuid4()),
        "name": name,
        "description": description,
        "state": {},
        "memory": {},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    wf = await workflow_dal.create_workflow(data)

    wf_id = wf["id"]
    now = datetime.now(timezone.utc).isoformat()
    await node_dal.create_node({
        "id": str(uuid.uuid4()),
        "workflow_id": wf_id,
        "node_type": "start",
        "name": "Start",
        "description": "",
        "config": {},
        "created_at": now,
    })
    await node_dal.create_node({
        "id": str(uuid.uuid4()),
        "workflow_id": wf_id,
        "node_type": "end",
        "name": "End",
        "description": "",
        "config": {},
        "created_at": now,
    })
    logger.info("Auto-created Start and End nodes for workflow %s", wf_id)

    return wf


async def get_workflow(workflow_id: str) -> dict[str, Any]:
    wf = await workflow_dal.get_workflow(workflow_id)
    if not wf:
        raise WorkflowNotFoundError(workflow_id)
    return wf


async def list_workflows(limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    workflows = await workflow_dal.list_workflows(limit=limit, offset=offset)
    for wf in workflows:
        wf["node_count"] = wf.pop("nodes", [{"count": 0}])[0]["count"]
        wf["edge_count"] = wf.pop("edges", [{"count": 0}])[0]["count"]

    workflow_ids = [wf["id"] for wf in workflows]
    trigger_nodes = await node_dal.list_trigger_nodes_by_workflow_ids(workflow_ids)

    triggers_by_wf: dict[str, list[dict[str, str]]] = {}
    for tn in trigger_nodes:
        wf_id = tn["workflow_id"]
        service = (tn.get("config") or {}).get("trigger_service", "unknown")
        triggers_by_wf.setdefault(wf_id, []).append(
            {"trigger_service": service}
        )

    for wf in workflows:
        wf["triggers"] = triggers_by_wf.get(wf["id"], [])

    return workflows


async def update_workflow(workflow_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    await get_workflow(workflow_id)
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    result = await workflow_dal.update_workflow(workflow_id, updates)
    if not result:
        raise WorkflowNotFoundError(workflow_id)
    return result


async def delete_workflow(workflow_id: str) -> bool:
    await get_workflow(workflow_id)
    await edge_dal.delete_edges_by_workflow(workflow_id)
    await node_dal.delete_nodes_by_workflow(workflow_id)
    return await workflow_dal.delete_workflow(workflow_id)


def _validate_node_type(node_type: str) -> None:
    if node_type not in USER_CREATABLE_TYPES:
        valid = ", ".join(sorted(USER_CREATABLE_TYPES))
        raise InvalidNodeConfigError(
            node_type, f"Must be one of: {valid}"
        )


async def _validate_single_start(workflow_id: str) -> None:
    """Ensure only one start node exists per workflow."""
    nodes = await node_dal.list_nodes_by_workflow(workflow_id)
    if any(n["node_type"] == "start" for n in nodes):
        raise InvalidNodeConfigError(
            "start", "Workflow already has a Start node"
        )


async def add_node(
    workflow_id: str,
    node_type: str,
    name: str,
    description: str = "",
    config: dict[str, Any] | None = None,
    department_id: str | None = None,
) -> dict[str, Any]:
    await get_workflow(workflow_id)
    _validate_node_type(node_type)
    if node_type == "start":
        await _validate_single_start(workflow_id)
    now = datetime.now(timezone.utc).isoformat()
    data: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "workflow_id": workflow_id,
        "node_type": node_type,
        "name": name,
        "description": description,
        "config": config or {},
        "created_at": now,
    }
    if department_id:
        data["department_id"] = department_id
    node = await node_dal.create_node(data)
    node["auto_created_nodes"] = []
    node["auto_created_edges"] = []
    return node


async def update_node(node_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    existing = await node_dal.get_node(node_id)
    if not existing:
        raise NodeNotFoundError(node_id)
    result = await node_dal.update_node(node_id, updates)
    if not result:
        raise NodeNotFoundError(node_id)
    return result


async def update_node_position(node_id: str, x: float, y: float) -> dict[str, Any]:
    existing = await node_dal.get_node(node_id)
    if not existing:
        raise NodeNotFoundError(node_id)
    result = await node_dal.update_node_position(node_id, x, y)
    if not result:
        raise NodeNotFoundError(node_id)
    return result


async def delete_node(node_id: str) -> bool:
    existing = await node_dal.get_node(node_id)
    if not existing:
        raise NodeNotFoundError(node_id)
    await edge_dal.delete_edges_by_node(node_id)
    return await node_dal.delete_node(node_id)


# ---------------------------------------------------------------------------
# Edge validation
# ---------------------------------------------------------------------------


_CORE_TYPES = {"start", "end", "supervisor", "agent", "human"}

_VALID_SIMPLE_EDGES: set[tuple[str, str]] = {
    ("start", "supervisor"),
    ("start", "agent"),
    ("agent", "supervisor"),
    ("human", "supervisor"),
    ("supervisor", "end"),
    ("agent", "end"),
    ("agent", "agent"),
    ("human", "agent"),
    ("agent", "human"),
    ("human", "end"),
}

_VALID_CONDITIONAL_EDGES: set[tuple[str, str]] = {
    ("supervisor", "agent"),
    ("supervisor", "human"),
    ("agent", "agent"),
}


async def _validate_edge_nodes(
    workflow_id: str,
    source_id: str,
    target_id: str,
    condition: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Validate edge constraints and return the node_map for further use."""
    if source_id == target_id:
        raise InvalidEdgeError("Source and target cannot be the same node")

    nodes = await node_dal.list_nodes_by_workflow(workflow_id)
    node_map = {n["id"]: n for n in nodes}

    if source_id not in node_map:
        raise InvalidEdgeError(f"Source node '{source_id}' not in workflow")
    if target_id not in node_map:
        raise InvalidEdgeError(f"Target node '{target_id}' not in workflow")

    source_type = node_map[source_id]["node_type"]
    target_type = node_map[target_id]["node_type"]

    if target_type == "start" and source_type != "trigger":
        raise InvalidEdgeError("Start node cannot be an edge target (except from a Trigger)")
    if source_type == "end":
        raise InvalidEdgeError("End node cannot be an edge source")
    if source_type == "trigger" and target_type != "start":
        raise InvalidEdgeError("Trigger node can only connect to a Start node")

    if source_type in _CORE_TYPES and target_type in _CORE_TYPES:
        pair = (source_type, target_type)
        if condition:
            if pair not in _VALID_CONDITIONAL_EDGES:
                raise InvalidEdgeError(
                    f"Conditional edge from {source_type} to {target_type} "
                    "is not allowed"
                )
        else:
            if pair not in _VALID_SIMPLE_EDGES:
                raise InvalidEdgeError(
                    f"Simple edge from {source_type} to {target_type} "
                    "is not allowed"
                )

    if condition and source_type == "agent" and target_type == "agent":
        src_created = node_map[source_id].get("created_at", "")
        tgt_created = node_map[target_id].get("created_at", "")
        if tgt_created and src_created and tgt_created < src_created:
            src_name = node_map[source_id].get("name", source_id)
            tgt_name = node_map[target_id].get("name", target_id)
            logger.warning(
                "Conditional edge from '%s' to '%s' appears reversed "
                "(target was created before source). Verify the intended "
                "flow direction.",
                src_name,
                tgt_name,
            )

    return node_map


async def _create_edge_row(
    workflow_id: str,
    source_id: str,
    target_id: str,
    condition: str | None = None,
    source_handle: str | None = None,
    target_handle: str | None = None,
) -> dict[str, Any]:
    data = {
        "id": str(uuid.uuid4()),
        "workflow_id": workflow_id,
        "source_id": source_id,
        "target_id": target_id,
        "condition": condition,
        "source_handle": source_handle,
        "target_handle": target_handle,
    }
    return await edge_dal.create_edge(data)


# ---------------------------------------------------------------------------
# Public edge API
# ---------------------------------------------------------------------------


async def add_edge(
    workflow_id: str,
    source_id: str,
    target_id: str,
    condition: str | None = None,
    source_handle: str | None = None,
    target_handle: str | None = None,
) -> dict[str, Any]:
    await get_workflow(workflow_id)
    await _validate_edge_nodes(workflow_id, source_id, target_id, condition)

    edge = await _create_edge_row(
        workflow_id, source_id, target_id, condition,
        source_handle=source_handle, target_handle=target_handle,
    )

    return {
        "auto_created_nodes": [],
        "auto_created_edges": [],
        "primary_edge": edge,
    }


async def delete_edge(edge_id: str) -> bool:
    existing = await edge_dal.get_edge(edge_id)
    if not existing:
        raise EdgeNotFoundError(edge_id)
    return await edge_dal.delete_edge(edge_id)


async def get_manifest(workflow_id: str) -> dict[str, Any]:
    """Export the full workflow configuration as a JSON-serializable dict."""
    wf = await get_workflow(workflow_id)
    nodes = await node_dal.list_nodes_by_workflow(workflow_id)
    edges = await edge_dal.list_edges_by_workflow(workflow_id)
    return {
        "id": wf["id"],
        "name": wf.get("name", ""),
        "description": wf.get("description", ""),
        "nodes": nodes,
        "edges": edges,
        "state_config": wf.get("state", {}),
        "memory_config": wf.get("memory", {}),
        "pii_guard_config": wf.get("pii_guard_config"),
    }
