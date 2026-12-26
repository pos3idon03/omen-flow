"""Core WorkflowManager: orchestrates CRUD through the DAL layer."""

import uuid
from datetime import datetime, timezone
from typing import Any

from app.dal import workflow_dal, node_dal, edge_dal
from app.features.workflow.arrows import has_supervisor, problem_with
from app.models.enums import RouterType
from app.models.nodes import RETIRED_TYPES, USER_CREATABLE_TYPES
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
    stored = await get_workflow(workflow_id)
    if (use_soul := updates.pop("use_soul", None)) is not None:
        updates["state"] = {**(stored.get("state") or {}), "use_soul": use_soul}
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


def validate_node_type(node_type: str) -> None:
    if node_type in RETIRED_TYPES:
        raise InvalidNodeConfigError(
            node_type, "This kind of node can no longer be added. Agents read documents and knowledge bases themselves, "
            "and arrows and Decision nodes say which step comes next.",
        )
    if node_type not in USER_CREATABLE_TYPES:
        valid = ", ".join(sorted(USER_CREATABLE_TYPES))
        raise InvalidNodeConfigError(
            node_type, f"Must be one of: {valid}"
        )


def validate_single(node_type: str, others: list[dict[str, Any]]) -> None:
    """Ensure only one start and one end node exist per workflow."""
    if node_type in ("start", "end") and any(n.get("node_type") == node_type for n in others):
        raise InvalidNodeConfigError(node_type, f"Workflow already has {'a Start' if node_type == 'start' else 'an End'} node")


def _checked_config(node_type: str, config: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
    """``config`` with the kind of a Code step or a Decision, which stays the ``stored`` one when it says none."""
    if node_type == "transformer":
        kind = config.get("transform_type") or stored["transform_type"]
        if kind not in ("code", stored["transform_type"]):
            raise InvalidNodeConfigError(node_type, "A Code step runs code. Its transform_type must be 'code'.")
        return {**config, "transform_type": kind}
    if node_type == "router":
        kind = config.get("router_type") or stored["router_type"]
        if kind not in (RouterType.RULE, RouterType.DECISION):
            raise InvalidNodeConfigError(
                node_type, "A Decision goes by rules or asks a decision model. Its router_type must be 'rule' or 'decision'.",
            )
        return {**config, "router_type": kind}
    return config


async def add_node(
    workflow_id: str,
    node_type: str,
    name: str,
    description: str = "",
    config: dict[str, Any] | None = None,
    department_id: str | None = None,
) -> dict[str, Any]:
    await get_workflow(workflow_id)
    validate_node_type(node_type)
    config = _checked_config(node_type, config or {}, {"transform_type": "code", "router_type": "rule"})
    validate_single(node_type, await node_dal.list_nodes_by_workflow(workflow_id))
    now = datetime.now(timezone.utc).isoformat()
    data: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "workflow_id": workflow_id,
        "node_type": node_type,
        "name": name,
        "description": description,
        "config": config,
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
    if updates.get("config") is not None:
        # What the engine takes for a stored node that does not say its kind.
        stored = {"transform_type": "json", "router_type": "rule", **(existing.get("config") or {})}
        updates = {**updates, "config": _checked_config(existing["node_type"], updates["config"], stored)}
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


async def _validate_edge_nodes(
    workflow_id: str,
    source_id: str,
    target_id: str,
    condition: str | None = None,
) -> None:
    """Every step can lead to every other one, also to an earlier one, and to End. ``arrows`` says how many may leave it."""
    if source_id == target_id:
        raise InvalidEdgeError("Source and target cannot be the same node")

    nodes = await node_dal.list_nodes_by_workflow(workflow_id)
    node_map = {n["id"]: n for n in nodes}

    if source_id not in node_map:
        raise InvalidEdgeError(f"Source node '{source_id}' not in workflow")
    if target_id not in node_map:
        raise InvalidEdgeError(f"Target node '{target_id}' not in workflow")

    source = node_map[source_id]
    source_type = source["node_type"]
    target_type = node_map[target_id]["node_type"]

    if target_type == "start" and source_type != "trigger":
        raise InvalidEdgeError("Start node cannot be an edge target (except from a Trigger)")
    if target_type == "trigger":
        raise InvalidEdgeError("Trigger node cannot be an edge target")
    if source_type == "end":
        raise InvalidEdgeError("End node cannot be an edge source")
    if source_type == "trigger" and target_type != "start":
        raise InvalidEdgeError("Trigger node can only connect to a Start node")
    if source_type == "start" and target_type == "end":
        raise InvalidEdgeError("Start node must lead to a step, not to the End node")
    if has_supervisor(nodes):
        return

    if condition and source_type not in ("router", "human"):
        raise InvalidEdgeError("Only the arrows of a Decision or an Approval can have a condition")
    drawn = [e for e in await edge_dal.list_edges_by_workflow(workflow_id) if e["source_id"] == source_id]
    if any(e["target_id"] == target_id and (e.get("condition") or None) == (condition or None) for e in drawn):
        raise InvalidEdgeError("These two steps are already connected.")
    if problem := problem_with(source, [*drawn, {"target_id": target_id, "condition": condition}]):
        raise InvalidEdgeError(problem)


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
