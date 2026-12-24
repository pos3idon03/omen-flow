"""Build a versioned JSON export bundle from selected workflows and agents."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.dal import agent_dal, tool_dal
from app.dtos.exchange_dto import (
    CURRENT_SCHEMA_VERSION,
    ExportBundleResponse,
    ExportedAgent,
    ExportedWorkflow,
    ImportWarning,
)
from app.features.exchange.artifact_references import name_artifacts
from app.features.exchange.sanitizer import (
    sanitize_agent_for_export,
    sanitize_workflow_for_export,
)
from app.features.exchange.tool_references import name_tools
from app.features.workflow import workflow_manager
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def export_bundle(
    workflow_ids: list[str],
    agent_ids: list[str],
    source_instance: str = "",
) -> tuple[ExportBundleResponse, list[ImportWarning]]:
    """Collect manifests and agent configs, sanitize, and wrap in a bundle.

    Returns the bundle and what was left out of it. That list is not in the bundle, and the route does not pass it on.
    """
    if not workflow_ids and not agent_ids:
        raise WorkflowBuilderError(
            "At least one workflow_id or agent_id is required", status_code=400,
        )

    all_warnings: list[ImportWarning] = []
    exported_workflows: list[ExportedWorkflow] = []
    exported_agents: list[ExportedAgent] = []

    tools = await tool_dal.list_tools()

    for wf_id in workflow_ids:
        wf_data = await _export_single_workflow(wf_id)
        sanitized, warnings = sanitize_workflow_for_export(wf_data)
        await name_artifacts([node["config"] for node in sanitized.get("nodes", [])], [node.get("config") or {} for node in wf_data.get("nodes", [])])
        for node in sanitized.get("nodes", []):
            name_tools(node["config"], node.get("name", ""), "node", tools, warnings)
        all_warnings.extend(warnings)
        exported_workflows.append(ExportedWorkflow(**sanitized))

    for ag_id in agent_ids:
        ag_data = await _export_single_agent(ag_id)
        sanitized, warnings = sanitize_agent_for_export(ag_data)
        await name_artifacts([sanitized["config"]], [ag_data["config"] or {}])
        name_tools(sanitized["config"], sanitized["name"], "agent", tools, warnings)
        all_warnings.extend(warnings)
        exported_agents.append(ExportedAgent(**sanitized))

    bundle = ExportBundleResponse(
        schema_version=CURRENT_SCHEMA_VERSION,
        exported_at=datetime.now(timezone.utc),
        source_instance=source_instance,
        workflows=exported_workflows,
        agents=exported_agents,
    )
    return bundle, all_warnings


async def _export_single_workflow(workflow_id: str) -> dict[str, Any]:
    """Fetch a full workflow manifest via the existing manager."""
    manifest = await workflow_manager.get_manifest(workflow_id)
    manifest["id"] = str(manifest["id"])
    for node in manifest.get("nodes", []):
        node["id"] = str(node.get("id", ""))
        node["workflow_id"] = str(node.get("workflow_id", ""))
    for edge in manifest.get("edges", []):
        edge["id"] = str(edge.get("id", ""))
        edge["workflow_id"] = str(edge.get("workflow_id", ""))
        edge["source_id"] = str(edge.get("source_id", ""))
        edge["target_id"] = str(edge.get("target_id", ""))
    return manifest


async def _export_single_agent(agent_id: str) -> dict[str, Any]:
    """Fetch a standalone agent row."""
    row = await agent_dal.get_agent(agent_id)
    if not row:
        raise WorkflowBuilderError(
            f"Agent '{agent_id}' not found", status_code=404,
        )
    return {
        "id": str(row["id"]),
        "name": row.get("name", ""),
        "description": row.get("description", ""),
        "config": row.get("config", {}),
        "department_id": row.get("department_id"),
    }
