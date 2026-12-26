"""The proposed changes of a saved workflow as a new workflow. The original is read once, and never written.

The import does not fit here: it takes a file without roles, approvals of code, the settings of tools and ids of this
installation, refuses the older kinds of steps, and keeps the half that was written when a write fails.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.dal import edge_dal, node_dal, schedule_dal, tool_dal, workflow_dal
from app.dal.agent_planner_dal import workflow_planner as dal
from app.features.agents.planning_runs import meta
from app.features.agents.tool_catalogue import CatalogueEntry, build_tool_catalogue
from app.features.settings.settings_manager import get_system_decision_configs
from app.features.workflow import workflow_manager
from app.features.workflow_planner import guidance, saved_workflow, turns
from app.features.workflow_planner.changes import Made, apply_changes, check_changes
from app.features.workflow_planner.media import makers_here
from app.features.workflow_planner.plan import PlanRefusedError
from app.features.workflow_planner.saved_workflow import Graph
from app.models.agent_link import link_of, of_the_agent, unlinked
from app.utils.errors import ChangesDoNotFitError, NoSuchChangesError, NoSuchWorkflowError, WorkflowChangedError, WorkflowNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)

NO_ACCESS = "The copy is given to no job position yet. Choose under Job Positions who may use it."
NO_SCHEDULE = "The schedule was not copied. Set one on the Workflows page if the copy should start by itself."
UNLINKED = "The step '{}' was linked to an agent. It has changes of its own now, so in the copy it is linked no more."
_BESIDE, _BELOW = 330, 200  # from one step to the next on the canvas, where a step is 250 wide and 120 high


async def make_copy(conversation_id: str, message_id: str, name: str | None) -> dict[str, Any]:
    """The id and the name of the new workflow, and what is left to do in it. The caller has checked whose conversation it is."""
    message = await dal.get_message(message_id, conversation_id)
    wanted = meta(message).get(turns.TO_COPY) if message else None
    if not wanted:
        raise NoSuchChangesError()
    if not (workflow_id := await dal.workflow_of(conversation_id)):
        raise NoSuchWorkflowError()
    try:
        manifest = await workflow_manager.get_manifest(workflow_id)
    except WorkflowNotFoundError:
        raise NoSuchWorkflowError() from None
    saved, base = saved_workflow.graph_of(manifest)
    if base != meta(message)[turns.CHANGES]["base"]:
        raise WorkflowChangedError()

    tools = await build_tool_catalogue()
    made, notes = await _made_again(wanted, saved, tools)
    kept, left_out = _without_triggers(made.graph)
    ids = {node_id: str(uuid.uuid4()) for node_id in kept}
    rows = _rows(manifest, made, kept, ids, await tool_dal.list_tools())
    own_name = name or (made.graph.name if made.graph.name != saved.name else f"{saved.name} (changed)")
    workflow = {
        "id": str(uuid.uuid4()), "name": await _free_name(own_name), "description": made.graph.description,
        "state": _in_the_copy(manifest["state_config"] or {}, ids), "memory": _in_the_copy(manifest["memory_config"] or {}, ids),
        "pii_guard_config": manifest["pii_guard_config"], "created_at": datetime.now(UTC).isoformat(),
    }
    notes += _unlink_changed(rows[0], manifest, ids)
    await _write_all(workflow, *rows)
    notes += [f"The trigger '{trigger}' was not copied, so only the original hears it. Add one to the copy if it should too." for trigger in left_out]
    if await schedule_dal.get_schedule(manifest["id"]):
        notes.append(NO_SCHEDULE)
    return {"workflow_id": workflow["id"], "name": workflow["name"], "notes": [*notes, NO_ACCESS]}


async def _made_again(wanted: list[dict[str, Any]], saved: Graph, tools: list[CatalogueEntry]) -> tuple[Made, list[str]]:
    """The same checks as when they were proposed: a tool or a model may be gone since."""
    known = await saved_workflow.known_here(await makers_here(), tools)
    try:
        made = apply_changes(check_changes(wanted), saved, known, tools, saved_workflow.view_of(saved, known)[1])
    except PlanRefusedError:
        raise ChangesDoNotFitError() from None
    problems, notes = ([], []) if made.problems else await guidance.judge(saved, made, known)
    if made.problems or problems:
        raise ChangesDoNotFitError()
    has_decision_model = bool(await get_system_decision_configs())
    return made, notes + guidance.notes_on_changes(saved, made, known, tools, has_decision_model=has_decision_model)


def _without_triggers(graph: Graph) -> tuple[list[str], list[str]]:
    """The ids of the steps of the copy, and the names of what would start it from outside."""
    outside = [
        node_id for node_id, node in graph.nodes.items()
        if node["node_type"] == "trigger" and (node["config"].get("trigger_service") or "chat") != "chat"
    ]
    return [node_id for node_id in graph.nodes if node_id not in outside], [graph.names[node_id] for node_id in outside]


def _rows(
    manifest: dict[str, Any], made: Made, kept: list[str], ids: dict[str, str], tools: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The nodes and the edges. What no change has touched is as it was, but for the ids."""
    were, places = {str(row["id"]): row for row in manifest["nodes"]}, _places(manifest, made, kept)
    nodes = []
    for node_id in kept:
        node = made.graph.nodes[node_id]
        config = _with_ids_of_tools(node["config"], tools)
        if node_id in places:
            config = {**config, "position": places[node_id]}
        nodes.append({
            "id": ids[node_id], "node_type": node["node_type"], "name": node["name"], "description": node["description"],
            "department_id": were.get(node_id, {}).get("department_id"), "config": _in_the_copy(config, ids),
        })
    # Both answers of an approval may lead to one step. Elsewhere the graph has left the condition out.
    ends = {
        (str(row["source_id"]), str(row["target_id"]), condition): row
        for row in manifest["edges"] for condition in {row.get("condition") or None, None}
    }
    edges = [
        {"id": str(uuid.uuid4()), "source_id": ids[source], "target_id": ids[target], "condition": condition,
         **{key: ends.get((source, target, condition), {}).get(key) for key in ("source_handle", "target_handle")}}
        for source, target, condition in made.graph.arrows if source in ids and target in ids
    ]
    return nodes, edges


def _unlink_changed(nodes: list[dict[str, Any]], manifest: dict[str, Any], ids: dict[str, str]) -> list[str]:
    """A linked step whose config was changed gets a copy of its agent: the link would undo the change."""
    were, notes = {ids.get(str(row["id"])): row for row in manifest["nodes"]}, []
    for node in nodes:
        if link_of(node["config"]) and of_the_agent(node["config"]) != of_the_agent(_in_the_copy(were[node["id"]]["config"], ids)):
            node["config"] = unlinked(node["config"])
            notes.append(UNLINKED.format(node["name"]))
    return notes


def _in_the_copy(value: Any, ids: dict[str, str]) -> Any:
    """Every id of a step of the original, wherever a kind of step keeps it, as the id of its copy."""
    if isinstance(value, dict):
        return {ids.get(key, key): _in_the_copy(own, ids) for key, own in value.items()}
    if isinstance(value, list):
        return [_in_the_copy(own, ids) for own in value]
    return ids.get(value, value) if isinstance(value, str) else value


def _with_ids_of_tools(config: dict[str, Any], tools: list[dict[str, Any]]) -> dict[str, Any]:
    """A tool that a change has added is there by its name, and so is its approval."""
    skills, ids = [], {}
    for entry in config.get("skills") or []:
        if isinstance(entry, dict) and "id" not in entry and isinstance(tool := entry.get("tool"), dict) and not tool.get("id"):
            field = "source_tool" if tool.get("source_tool") else "name"
            found = next((str(row["id"]) for row in tools if row.get(field) == tool[field]), None)
            if not found:
                raise ChangesDoNotFitError()
            ids[tool["name"]] = entry = found
        if entry not in skills:
            skills.append(entry)
    if not ids:
        return config
    guards = {ids.get(key, key): own for key, own in (config.get("skill_approval_configs") or {}).items()}
    return {**config, "skills": skills, "skill_approval_configs": guards}


def _places(manifest: dict[str, Any], made: Made, kept: list[str]) -> dict[str, dict[str, Any]]:
    """The new steps stand in a column beside all others. None when a step has no place: then the editor lays out all."""
    places = {str(row["id"]): (row.get("config") or {}).get("position") for row in manifest["nodes"]}
    places = {
        node_id: at for node_id, at in places.items()
        if node_id in kept and isinstance(at, dict) and all(isinstance(at.get(axis), (int, float)) for axis in ("x", "y"))
    }
    new = [node_id for node_id in kept if node_id not in places]
    if not places or any(node_id not in made.added for node_id in new):
        return places
    beside, top = max(at["x"] for at in places.values()) + _BESIDE, min(at["y"] for at in places.values())
    return places | {node_id: {"x": beside, "y": top + number * _BELOW} for number, node_id in enumerate(new)}


async def _free_name(name: str) -> str:
    free, number = name, 2
    while await workflow_dal.is_name_taken(free):
        free, number = f"{name} ({number})", number + 1
    return free


async def _write_all(workflow: dict[str, Any], nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
    """All of it or nothing, also when the request is cancelled."""
    of_it = {"workflow_id": workflow["id"]}
    try:
        await workflow_dal.create_workflow(workflow)
        for node in nodes:
            await node_dal.create_node({**node, **of_it, "created_at": workflow["created_at"]})
        for edge in edges:
            await edge_dal.create_edge({**edge, **of_it})
    except BaseException:
        try:
            await workflow_manager.delete_workflow(workflow["id"])
        except WorkflowNotFoundError:
            pass  # not even that was written
        except Exception as exc:
            logger.error("Half a copy not taken back: workflow=%s error=%s", workflow["id"], type(exc).__name__)
        raise
    logger.info("Workflow copied with changes: workflow=%s", workflow["id"])
