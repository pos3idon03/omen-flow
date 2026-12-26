"""A saved workflow as the workflow planner sees it: its steps by their names, and only what ``editor_fields`` allows."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from app.dal import agent_dal, llm_dal, rag_dal, tool_dal
from app.features.agents.tool_catalogue import CONNECTED_APPS, CatalogueEntry
from app.features.templates.catalogue import artifacts_here
from app.features.workflow.arrows import APPROVED, REJECTED, has_supervisor
from app.features.workflow.workflow_manager import get_manifest
from app.features.workflow_planner.builder import key_of_tool
from app.features.workflow_planner.editor_fields import (
    FIELDS, GONE, OTHER, Known, app_channels, kind_of, model_name, read, saved_at,
)
from app.features.workflow_planner.media import Maker
from app.features.workflow_planner.plan import (
    END, MAX_TEXT, Agent, Approval, Code, Makes, ModelDecision, Plan, Rule, RuleDecision, Step, Way, key_of,
)
from app.utils.errors import WorkflowBuilderError

MAX_VIEW = 80_000  # characters of a workflow that a model reads
_LIMITS = (MAX_TEXT, 8_000, 3_000, 1_000, 300)  # of one text, tried until the whole is short enough
CUT = " (The rest is left out.)"
TOO_LARGE = "This workflow is too large for the workflow planner. Please change it in the editor."


class _Older(Agent):
    """A step of a kind that nobody can add any more. It may have led to several others."""

    then: list[str]

    def ways(self) -> list[Way]:
        return [(name, None) for name in self.then]


Arrow = tuple[str, str, str | None]  # the ids of two steps, and the condition


@dataclass
class Graph:
    """A workflow in memory. A change makes a new one: the saved one stays as it was read."""

    name: str
    description: str
    nodes: dict[str, dict[str, Any]]
    arrows: list[Arrow]
    names: dict[str, str]  # by the id of the step. No two are the same step for the engine
    more: dict[str, Any] = field(default_factory=dict)  # what the check of the engine needs beside them

    def id_of(self, name: str) -> str | None:
        return next((node_id for node_id, own in self.names.items() if key_of(own) == key_of(name)), None)

    def kind(self, node_id: str) -> str:
        return kind_of(self.nodes[node_id])

    def with_steps(self, known: Known) -> Known:
        return replace(known, steps=self.names)

    def as_workflow(self) -> dict[str, Any]:
        """For ``check_workflow``, which changes what it gets."""
        return json.loads(json.dumps({
            "id": "workflow", "name": self.name, "description": self.description, "nodes": list(self.nodes.values()),
            "edges": [
                {"id": f"arrow-{n}", "source_id": source, "target_id": target, "condition": condition, "source_handle": None, "target_handle": None}
                for n, (source, target, condition) in enumerate(self.arrows)
            ],
            **self.more,
        }, default=str))


async def known_here(makers: Sequence[Maker], tools: Sequence[CatalogueEntry]) -> Known:
    """``tools`` is the catalogue, for what the connected apps in it may do."""
    times = Counter(key_of_tool(tool["name"]) for tool in tools)
    return Known(
        steps={},
        tools={str(row["id"]): row["name"] for row in await tool_dal.list_tools()},
        stores={str(row["id"]): row["name"] for row in await rag_dal.list_stores(include_thread_scoped=False)},
        models={str(row["id"]): f"{row['vendor_name']}/{row['name']}" for row in await llm_dal.list_llm_configs()},
        makers=makers,
        artifacts=await artifacts_here(),
        agents={str(row["id"]): row for row in await agent_dal.list_agents()},
        apps={tool["name"]: tool for tool in tools if tool["category"] == CONNECTED_APPS and times[key_of_tool(tool["name"])] == 1},
    )


async def read_saved(workflow_id: str) -> tuple[Graph, str]:
    """The workflow as it is saved now, with its fingerprint."""
    return graph_of(await get_manifest(workflow_id))


def graph_of(manifest: dict[str, Any]) -> tuple[Graph, str]:
    nodes = {
        str(row["id"]): {
            "id": str(row["id"]), "node_type": row["node_type"], "name": row.get("name") or "", "description": row.get("description") or "",
            "config": {key: value for key, value in (row.get("config") or {}).items() if key != "position"},
        } for row in manifest["nodes"]
    }
    supervised = has_supervisor(list(nodes.values()))
    arrows = list(dict.fromkeys(
        # Elsewhere a condition does nothing: ``_settle_arrows`` of the compiler.
        (source, target, (row.get("condition") or None) if supervised or nodes[source]["node_type"] == "human" else None)
        for row in manifest["edges"] if (source := str(row["source_id"])) in nodes and (target := str(row["target_id"])) in nodes
    ))
    more = {key: manifest[key] for key in ("state_config", "memory_config", "pii_guard_config")}
    graph = Graph(manifest["name"] or "", manifest["description"] or "", nodes, arrows, _names(nodes), more)
    parts = [graph.name, graph.description, sorted(nodes.items()), sorted(arrows, key=str)]
    return graph, hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


async def fingerprint_of(workflow_id: str) -> str:
    """It changes with every change of the workflow that is saved, but not when a step only moves on the canvas."""
    return (await read_saved(workflow_id))[1]


def _names(nodes: dict[str, dict[str, Any]]) -> dict[str, str]:
    """By which the model and the person know the steps. A second one with the same name gets a number."""
    names, taken = {}, set()
    for node_id, node in sorted(nodes.items(), key=lambda item: kind_of(item[1]) not in ("start", "end", "trigger")):
        kind = kind_of(node)
        first = "End" if kind == "end" else "Start" if kind == "start" else " ".join(node["name"].split()) or node["node_type"]
        name, number = first, 2
        while key_of(name) in taken:
            name, number = f"{first} ({number})", number + 1
        taken.add(key_of(name))
        names[node_id] = name
    return {node_id: names[node_id] for node_id in nodes}


# -- what the model reads -----------------------------------------------------------------------


def view_of(graph: Graph, known: Known) -> tuple[str, set[tuple[str, str]]]:
    """The workflow as JSON for the model, and the fields that are not whole in it: they cannot be changed."""
    known = graph.with_steps(known)
    steps = {node_id: _step(node, known) for node_id, node in graph.nodes.items()}
    whole = {
        "name": graph.name, "description": graph.description,
        "arrows": [
            {"from": graph.names[source], "to": graph.names[target], **({"condition": condition} if condition else {})}
            for source, target, condition in graph.arrows
        ],
    }
    for limit in _LIMITS:
        short, cut = {}, set()
        for node_id, step in steps.items():
            short[node_id] = {key: _shorter(value, limit) for key, value in step.items()}
            cut |= {(node_id, key) for key, value in step.items() if short[node_id][key] != value}
        text = json.dumps({**whole, "steps": list(short.values())}, ensure_ascii=False, separators=(",", ":"))
        if len(text) <= MAX_VIEW:
            return text, cut
    raise WorkflowBuilderError(TOO_LARGE)


def _shorter(value: Any, limit: int) -> Any:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + CUT
    if isinstance(value, list):
        return [_shorter(own, limit) for own in value]
    return {key: _shorter(own, limit) for key, own in value.items()} if isinstance(value, dict) else value


def _step(node: dict[str, Any], known: Known) -> dict[str, Any]:
    kind = kind_of(node)
    said = {"name": known.steps[node["id"]], "kind": kind}
    for own in FIELDS[kind]:
        value = read(node, own, known)
        if own.key != "name" and value not in (None, "", [], own.default):
            said[own.key] = value
    if kind in ("agent", "approval", OTHER) and (model := model_name(node, known)):
        said["model"] = model
    if kind == "approval":
        said["has_a_role"] = bool(saved_at(node, ("config", "operational_role_id")))
    if apps := {app: channel for app, channel in app_channels(node, known).items() if channel}:
        said["where_apps_ask"] = apps
    if kind == "code":
        said["code_is_approved"] = bool(saved_at(node, ("config", "approved_code_hash")))
    return said | _older(node, known)


def _older(node: dict[str, Any], known: Known) -> dict[str, Any]:
    """What the model can read but not change: teams, debates and kinds of steps that nobody can add any more."""
    said: dict[str, Any] = {}
    if kind_of(node) == OTHER:
        said["type"] = node["node_type"]
        said |= {key: text for key in ("role", "task", "constraints", "structure") if (text := _text_at(node, "prompt", key))}
        if store := saved_at(node, ("config", "rag_store_id")):
            said["knowledge_store"] = known.stores.get(str(store), GONE)
        if saved_at(node, ("config", "gate_config", "enabled")):
            said["waits_for_an_approval"] = True
    if kind_of(node) == "rule_decision" and not saved_at(node, ("config", "conditions")):
        rules = saved_at(node, ("config", "rules"))
        if isinstance(rules, dict) and rules:
            said["older_rules"] = [{"when": str(when), "next": known.steps.get(str(to), GONE)} for when, to in rules.items()]
    if members := _parts(node, "crew_config", "members"):
        said["team"] = [
            {"name": str(own.get("name") or ""), "role": str(own.get("role") or ""),
             "tools": [known.tools.get(str(tool), GONE) for tool in own.get("tools") or []]} for own in members
        ]
    if sides := _parts(node, "debate_config", "perspectives"):
        said["debate"] = [{"name": str(own.get("name") or ""), "stance": str(own.get("stance") or "")} for own in sides]
    return said


def _text_at(node: dict[str, Any], *path: str) -> str:
    text = saved_at(node, ("config", *path))
    return text if isinstance(text, str) else ""


def _parts(node: dict[str, Any], *path: str) -> list[dict[str, Any]]:
    mode = saved_at(node, ("config", "execution_mode"))
    parts = saved_at(node, ("config", *path)) if path[0].startswith(mode or "solo") else None
    return [part for part in parts if isinstance(part, dict)] if isinstance(parts, list) else []


# -- the same steps as a plan has them ----------------------------------------------------------


def as_plan(graph: Graph, known: Known) -> Plan | None:
    """The workflow in the form that ``checks`` can judge, the first step first. None for one that it cannot judge.

    Nothing is checked or refused here: a saved workflow need not keep to the limits of a plan.
    """
    if has_supervisor(list(graph.nodes.values())):
        return None
    first = next((graph.names[target] for source, target, _ in graph.arrows if graph.kind(source) == "start"), None)
    steps = [step_of(graph, node_id, known) for node_id in graph.nodes if graph.kind(node_id) not in ("start", "end", "trigger")]
    if first is None or key_of(first) == END or not steps:
        return None
    steps.sort(key=lambda step: key_of(step.name) != key_of(first))
    return Plan.model_construct(name=graph.name, description=graph.description, steps=steps)


def step_of(graph: Graph, node_id: str, known: Known) -> Step:
    node, known = graph.nodes[node_id], graph.with_steps(known)
    ways = [(graph.names[target], condition) for source, target, condition in graph.arrows if source == node_id]
    kind = kind_of(node)
    said = {own.key: read(node, own, known) for own in FIELDS[kind]} | {"name": known.steps[node["id"]], "why": node["description"]}
    then = ways[0][0] if ways else "End"
    match kind:
        case "agent":
            makes = said.pop("makes")
            return Agent.model_construct(
                **said, kind=kind, next=then, only_reads=False, needs_knowledge=bool(said["knowledge_store"]),
                makes=Makes.model_construct(**makes) if makes else None,
            )
        case "approval":
            by_answer = {condition: name for name, condition in ways}
            every = by_answer.get(None, "End")
            return Approval.model_construct(**said, kind=kind, approved=by_answer.get(APPROVED, every), rejected=by_answer.get(REJECTED, every))
        case "code":
            return Code.model_construct(**said | {"sample_input": _data_in(said["sample_input"]), "code": said["code"] or ""}, kind=kind, next=then)
        case "rule_decision" if said["rules"]:
            rules = [Rule.model_construct(**rule) for rule in said.pop("rules") if rule["next"] != GONE]
            said["otherwise"] = said["otherwise"] if said["otherwise"] not in (None, GONE) else "End"
            return RuleDecision.model_construct(**said, kind=kind, rules=rules)
        case "rule_decision" | "model_decision":
            unsure = said.get("when_unsure")
            return ModelDecision.model_construct(
                **said | {"when_unsure": unsure if unsure not in (None, GONE) else then}, kind="model_decision", choices=[name for name, _ in ways],
            )
    # What it gives is not known, so nothing is said about the step after it.
    return _Older.model_construct(**said, kind="agent", next=then, then=[name for name, _ in ways] or [then], output=None, tools=[], makes=None, needs_knowledge=False, only_reads=False)


def _data_in(text: str | None) -> Any:
    try:
        return json.loads(text or "")
    except (ValueError, RecursionError):
        return None
