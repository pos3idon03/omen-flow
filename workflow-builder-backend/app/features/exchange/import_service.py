"""Import a JSON bundle into the current instance, creating new entities."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from app.dal import agent_dal, edge_dal, node_dal, skill_dal, workflow_dal, llm_dal, tool_dal
from app.dtos.exchange_dto import (
    CURRENT_SCHEMA_VERSION,
    ImportBundleResponse,
    ImportWarning,
    ImportedEntityRef,
)
from app.features.agents.linked_agents import settled
from app.features.approvals.approval_settings import validate_approval_settings
from app.features.exchange.artifact_references import find_artifacts
from app.features.exchange.tool_references import Installation, check_tools, find_tools, warn_without_role
from app.features.rag.conversation_stores import check_connection
from app.features.skills.for_agents import as_uuid
from app.features.templates.placement import validate_artifacts
from app.features.versioning import version_service
from app.features.workflow import workflow_manager
from app.features.workflow.llm_provider import check_keys_of_config, media_options_of, validate_model_address
from app.graph.nodes.router_node import problem_with_shape
from app.models.agent_link import LINK, OF_THE_STEP, link_of, unlinked
from app.models.prompt import prompt_of
from app.utils.errors import AddressNotAllowedError, AgentOfStepGoneError, KeyForAnotherAddressError, WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)

MAX_BUNDLE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB


def validate_bundle(raw: dict[str, Any]) -> None:
    """Validate that the JSON payload matches the expected bundle schema."""
    version = raw.get("schema_version")
    if not version:
        raise WorkflowBuilderError(
            "Missing 'schema_version' in bundle", status_code=400,
        )
    if version != CURRENT_SCHEMA_VERSION:
        raise WorkflowBuilderError(
            f"Unsupported schema_version '{version}'; expected '{CURRENT_SCHEMA_VERSION}'",
            status_code=400,
        )
    if not isinstance(raw.get("workflows"), list):
        raise WorkflowBuilderError(
            "Bundle 'workflows' must be an array", status_code=400,
        )
    if not isinstance(raw.get("agents"), list):
        raise WorkflowBuilderError(
            "Bundle 'agents' must be an array", status_code=400,
        )
    if not raw["workflows"] and not raw["agents"]:
        raise WorkflowBuilderError(
            "Bundle contains no workflows or agents", status_code=400,
        )


async def import_bundle(raw: dict[str, Any], author: str | None = None) -> ImportBundleResponse:
    """Parse, remap, and persist all entities from a bundle."""
    warnings: list[ImportWarning] = []
    await check_bundle(raw, warnings)

    created_workflows: list[ImportedEntityRef] = []
    created_agents: list[ImportedEntityRef] = []

    existing_names = await _fetch_existing_workflow_names()
    here = Installation(await tool_dal.list_tools(), {str(row["id"]) for row in await skill_dal.list_skills()})

    for wf_data in raw.get("workflows", []):
        ref = await _import_single_workflow(wf_data, existing_names, here, warnings)
        created_workflows.append(ref)
        existing_names.add(ref.name)

    for ag_data in raw.get("agents", []):
        ref = await _import_single_agent(ag_data, here, warnings, author)
        created_agents.append(ref)

    return ImportBundleResponse(
        workflows=created_workflows,
        agents=created_agents,
        warnings=warnings,
    )


async def check_bundle(raw: dict[str, Any], warnings: list[ImportWarning] | None = None) -> None:
    """Refuse the bundle before anything is created, so no half import is left behind.

    For an import, which gives its ``warnings``, the configs get the artifacts that are here first.
    """
    validate_bundle(raw)
    for wf in raw["workflows"]:
        _check_nodes(wf.get("nodes", []))
        for index, node in enumerate(wf.get("nodes", [])):
            workflow_manager.validate_node_type(node.get("node_type", "agent"))
            workflow_manager.validate_single(node.get("node_type", "agent"), wf["nodes"][:index])
    nodes = [node for wf in raw["workflows"] for node in wf.get("nodes", [])]
    for node in nodes:
        if _only_linked(node):
            await _linked(node)
    for kind, item in [*(("node", node) for node in nodes), *(("agent", agent) for agent in raw["agents"])]:
        if warnings is not None and isinstance(item.get("config"), dict):
            item["config"] = await find_artifacts(item["config"], str(item.get("name") or "Unnamed"), kind, warnings)
        prompt_of(item.get("config") or {})
        check_tools(item.get("config") or {}, item.get("name") or "Unnamed")
        await validate_approval_settings(item.get("config") or {})
        await validate_artifacts(item.get("config") or {})
        await check_connection(item.get("config") or {})
        llm_config = (item.get("config") or {}).get("llm_config")
        if isinstance(llm_config, dict):
            check_keys_of_config(llm_config)
            media_options_of(llm_config)


def _only_linked(node: dict[str, Any]) -> bool:
    """Whether a node has only a link to an agent, as in a plan of the workflow planner. An export has the whole step."""
    config = node.get("config") or {}
    return link_of(config) is not None and not set(config) - set(OF_THE_STEP)


async def _linked(node: dict[str, Any]) -> dict[str, Any]:
    """Its config with that of the agent, which must be here."""
    if not as_uuid(node["config"][LINK]["agent_id"]):
        raise AgentOfStepGoneError()
    return await settled(node.get("node_type", "agent"), node["config"])


def _check_nodes(nodes: list[dict[str, Any]]) -> None:
    """Refuse nodes that arrows and routes could not name, and what is no node or no rule at all."""
    ids: set[str] = set()
    for number, node in enumerate(nodes, 1):
        name, node_id = node.get("name") or f"Node {number}", node.get("id")
        problem = ""
        if node_id in (None, ""):
            problem = "has no id."
        elif str(node_id) in ids:
            problem = "has the same id as another node of its workflow."
        elif not isinstance(node.get("node_type", "agent"), str):
            problem = "has a node_type that is not a text."
        elif (conditions := (node.get("config") or {}).get("conditions")) is not None and (why := problem_with_shape(conditions)):
            problem = f"cannot be imported: {why}"
        if problem:
            raise WorkflowBuilderError(f"'{name}' {problem}", status_code=400)
        ids.add(str(node_id))


async def _import_single_workflow(
    wf_data: dict[str, Any],
    existing_names: set[str],
    here: Installation,
    warnings: list[ImportWarning],
) -> ImportedEntityRef:
    """Create a workflow with fresh UUIDs and remapped node/edge references."""
    original_id = str(wf_data.get("id", ""))
    name = _deduplicate_name(wf_data.get("name", "Imported Workflow"), existing_names)
    description = wf_data.get("description", "")

    new_wf_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    wf_row = await workflow_dal.create_workflow({
        "id": new_wf_id,
        "name": name,
        "description": description,
        "state": wf_data.get("state_config", {}),
        "memory": wf_data.get("memory_config", {}),
        "pii_guard_config": wf_data.get("pii_guard_config"),
        "created_at": now,
    })
    logger.info("Imported workflow '%s' as %s (was %s)", name, new_wf_id, original_id)

    node_id_map = {str(node.get("id", "")): str(uuid.uuid4()) for node in wf_data.get("nodes", [])}
    for node in wf_data.get("nodes", []):
        if _only_linked(node):
            config = await _linked(node)
        else:
            config = unlinked(_with_new_ids(node.get("config") or {}, node_id_map))  # an agent of another installation is not here
            config = find_tools(config, node.get("name", ""), "node", here, warnings)
            warn_without_role(config, node.get("name", ""), "node", warnings, asks_itself=node.get("node_type") == "human")
            await _check_llm_reference(config, node.get("name", ""), warnings)
            _forget_approval_of_code(config, node.get("name", ""), warnings)

        await node_dal.create_node({
            "id": node_id_map[str(node.get("id", ""))],
            "workflow_id": new_wf_id,
            "node_type": node.get("node_type", "agent"),
            "name": node.get("name", ""),
            "description": node.get("description", ""),
            "config": config,
            "created_at": now,
        })

    for edge in wf_data.get("edges", []):
        old_source = str(edge.get("source_id", ""))
        old_target = str(edge.get("target_id", ""))
        new_source = node_id_map.get(old_source)
        new_target = node_id_map.get(old_target)

        if not new_source or not new_target:
            wf_name = name
            warnings.append(ImportWarning(
                entity_type="workflow",
                entity_name=wf_name,
                field="edge",
                message=(
                    f"Skipped edge {old_source}->{old_target}: "
                    "source or target node not found in bundle"
                ),
            ))
            continue

        await edge_dal.create_edge({
            "id": str(uuid.uuid4()),
            "workflow_id": new_wf_id,
            "source_id": new_source,
            "target_id": new_target,
            "condition": edge.get("condition"),
            "source_handle": edge.get("source_handle"),
            "target_handle": edge.get("target_handle"),
        })

    return ImportedEntityRef(
        original_id=original_id,
        new_id=new_wf_id,
        name=name,
    )


def _with_new_ids(config: dict[str, Any], node_id_map: dict[str, str]) -> dict[str, Any]:
    """The routes of a Decision lead to the imported nodes. What names no node of the bundle stays as it is."""
    config = {
        key: node_id_map.get(value, value) if key in ("otherwise_route", "low_confidence_route") and isinstance(value, str) else value
        for key, value in config.items()
    }
    if isinstance(config.get("conditions"), list):
        config["conditions"] = [
            {**rule, "target": node_id_map.get(str(rule.get("target")), rule.get("target"))} if isinstance(rule, dict) else rule
            for rule in config["conditions"]
        ]
    return config


async def _import_single_agent(
    ag_data: dict[str, Any],
    here: Installation,
    warnings: list[ImportWarning],
    author: str | None,
) -> ImportedEntityRef:
    """Create a standalone agent from exported data."""
    original_id = str(ag_data.get("id", ""))
    name = ag_data.get("name", "Imported Agent")
    description = ag_data.get("description", "")
    config = find_tools(ag_data.get("config") or {}, name, "agent", here, warnings)
    warn_without_role(config, name, "agent", warnings)

    await _check_llm_reference(config, name, warnings)

    new_id = str(uuid.uuid4())
    row = await agent_dal.create_agent({
        "id": new_id,
        "name": name,
        "description": description,
        "config": config,
    })
    await version_service.record(version_service.ENTITY_AGENT, row, author, summary="Imported")
    logger.info("Imported agent '%s' as %s (was %s)", name, new_id, original_id)

    return ImportedEntityRef(
        original_id=original_id,
        new_id=new_id,
        name=name,
    )


def _forget_approval_of_code(config: dict[str, Any], node_name: str, warnings: list[ImportWarning]) -> None:
    """The code of a step was approved where the file was made, or written into the file: here nobody tried it yet."""
    if config.get("approved_code_hash"):
        config["approved_code_hash"] = None
    if config.get("transform_type") == "code" and config.get("code"):
        warnings.append(ImportWarning(
            entity_type="node",
            entity_name=node_name,
            field="config.approved_code_hash",
            message="The workflow does not start until somebody here tests and approves the code of this step",
        ))


def _deduplicate_name(name: str, existing: set[str]) -> str:
    """Append ' (imported)' or ' (imported N)' to avoid name collisions."""
    if name not in existing:
        return name
    candidate = f"{name} (imported)"
    if candidate not in existing:
        return candidate
    counter = 2
    while True:
        candidate = f"{name} (imported {counter})"
        if candidate not in existing:
            return candidate
        counter += 1


async def _fetch_existing_workflow_names() -> set[str]:
    """Load all current workflow names for deduplication."""
    rows = await workflow_dal.list_workflows(limit=10_000, offset=0)
    return {r.get("name", "") for r in rows}


async def _check_llm_reference(
    config: dict[str, Any],
    entity_name: str,
    warnings: list[ImportWarning],
) -> None:
    """Warn if the LLM referenced in config doesn't exist on this instance, or has a key for another address."""
    llm_config = config.get("llm_config")
    if not isinstance(llm_config, dict):
        return
    llm = llm_config.get("llm")
    if not isinstance(llm, dict):
        return
    vendor = llm.get("vendor_name", "")
    model = llm.get("name", "")
    if not vendor or not model:
        return

    existing = await llm_dal.get_llm_config_by_model(vendor, model)
    if not existing:
        warnings.append(ImportWarning(
            entity_type="node",
            entity_name=entity_name,
            field="llm_config.llm",
            message=f"LLM '{vendor}/{model}' not found on this instance; reconfigure after import",
        ))
        return
    try:
        await validate_model_address(config)
    except (KeyForAnotherAddressError, AddressNotAllowedError) as exc:
        warnings.append(ImportWarning(
            entity_type="node", entity_name=entity_name, field="llm_config.base_url", message=exc.message,
        ))
