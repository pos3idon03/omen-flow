"""Changes that were tried on a copy, as a list of what a person does in the editor, and what is wrong with them."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from typing import Any

from app.dtos.exchange_dto import CURRENT_SCHEMA_VERSION
from app.features.agents.tool_catalogue import CatalogueEntry
from app.features.exchange.import_service import check_bundle
from app.features.workflow.arrows import has_supervisor
from app.features.workflow.workflow_compiler import check_workflow
from app.features.workflow_planner.builder import outside_tools
from app.features.workflow_planner.changes import Made
from app.features.workflow_planner.checks import (
    code_problems, loop_problem, loops, notes_for_user, paid_without_approval, reached, step_problems, without_approval,
)
from app.features.workflow_planner.editor_fields import (
    FIELDS, HIDDEN_BY_MODE, TARGETS, EditorField, Known, as_shown, field_of, guards_in, interrupts_of, kind_of, model_name, read,
    rule_as_shown, saved_at, switched_on, tool_key, tool_name, tools_in,
)
from app.features.workflow_planner.plan import Agent, Code, Plan, key_of
from app.features.workflow_planner.saved_workflow import Graph, as_plan, step_of
from app.models.nodes import USER_CREATABLE_TYPES
from app.utils.errors import WorkflowBuilderError

NOT_CHECKED = (
    "This workflow is of an older kind, with a supervisor that chooses the steps. The app could check each change, but not the way "
    "through the whole workflow. Test it after you have saved the changes."
)
NO_WAY_IN = "No arrow leads from Start to a step, so nothing runs. Add one with add_arrow."
COMPARE = "The app cannot check here whether every step still waits for its approval. Compare the arrows yourself."
_BEFORE = "This was already so before, and the changes leave it:"
_MAX_BEFORE = 5
_GUARD = "Guard Config: "  # and the tool, as the editor calls the approval of its actions
_MAX_TOLD = 1_500  # characters of a value of the last changes that the model reads again


# -- what is wrong ------------------------------------------------------------------------------


async def judge(saved: Graph, made: Made, known: Known) -> tuple[list[str], list[str]]:
    """What is wrong with the changes, and what was wrong before them. A fault is the same one when its sentence is the same."""
    graph, before = made.graph, _with_new_names(saved, made.graph)
    problems, old = [], []
    if has_supervisor(list(graph.nodes.values())):
        old.append(NOT_CHECKED)
        around, changed = code_to_try(saved, made, known)
        problems += code_problems(Plan.model_construct(steps=[step for step in around.steps if step.name in changed]))
    else:
        was_wrong = _faults(before, known) | _old_loops(before, made, known)
        for problem in _faults(graph, known):
            (old if problem in was_wrong else problems).append(problem)
        if (wrong := await _refused_by_engine(graph)) and not problems:
            (old if wrong == await _refused_by_engine(before) else problems).append(wrong)
    for node_id, node in graph.nodes.items():
        if node == before.nodes.get(node_id) or node["node_type"] not in USER_CREATABLE_TYPES:
            continue
        if wrong := await _refused_by_import(node):
            same = node_id in before.nodes and await _refused_by_import(before.nodes[node_id]) == wrong
            (old if same else problems).append(wrong)
    notes = [note if note == NOT_CHECKED else f"{_BEFORE} {note}" for note in dict.fromkeys(old)]
    return list(dict.fromkeys(problems)), notes[:_MAX_BEFORE]


def _with_new_names(saved: Graph, graph: Graph) -> Graph:
    """So that a sentence about a renamed step is the same before and after."""
    nodes = {
        node_id: {**node, "name": graph.nodes[node_id]["name"] if node_id in graph.nodes else node["name"]}
        for node_id, node in saved.nodes.items()
    }
    return replace(saved, nodes=nodes, names={node_id: graph.names.get(node_id, name) for node_id, name in saved.names.items()})


def _faults(graph: Graph, known: Known) -> dict[str, None]:
    """What is wrong with the way through the steps, and with the steps. A dict, which keeps the order.

    Without a Start the engine begins with the steps that no arrow leads to, so nothing is said of the way in.
    """
    if plan := as_plan(graph, known):
        return dict.fromkeys(step_problems(plan, known.makers, known.artifacts))
    kinds = {graph.kind(node_id) for node_id in graph.nodes}
    return {NO_WAY_IN: None} if "start" in kinds and kinds - {"start", "end", "trigger"} else {}


def _old_loops(before: Graph, made: Made, known: Known) -> dict[str, None]:
    """The sentences of the loops that were there. A step that is put into one, or taken out of it, makes no new one."""
    then, now = as_plan(before, known), as_plan(made.graph, known)
    if not then or not now:
        return {}
    added, were = {key_of(made.graph.names[node_id]) for node_id in made.added}, loops(then)
    return {loop_problem(now, loop): None for loop in loops(now) if loop - added and any(loop - added <= old for old in were)}


async def _refused_by_engine(graph: Graph) -> str:
    try:
        await check_workflow(graph.as_workflow())
    except (WorkflowBuilderError, ValueError) as exc:
        return str(exc)
    return ""


async def _refused_by_import(node: dict[str, Any]) -> str:
    alone = {"id": "workflow", "name": "A step", "nodes": [deepcopy(node)], "edges": []}
    try:
        await check_bundle({"schema_version": CURRENT_SCHEMA_VERSION, "workflows": [alone], "agents": []})
    except (WorkflowBuilderError, ValueError) as exc:
        return str(exc)
    return ""


def code_to_try(saved: Graph, made: Made, known: Known) -> tuple[Plan, set[str]]:
    """The steps whose code or sample is new, with the steps around them, whose rules read their results."""
    changed = _with_new(saved, made, known, "code", "sample_input")
    plan = as_plan(made.graph, known)
    return plan or Plan.model_construct(steps=[step_of(made.graph, made.graph.id_of(name), known) for name in changed]), changed


def _with_new(saved: Graph, made: Made, known: Known, *keys: str) -> set[str]:
    """The names of the code steps in which one of these fields is new."""
    own = [field_of("code", key) for key in keys]
    return {
        made.graph.names[node_id] for node_id in made.graph.nodes if made.graph.kind(node_id) == "code"
        and any(_value(made.graph, node_id, field, known) != _value(saved, node_id, field, known) for field in own)
    }


def without_sample(plan: Plan, only: set[str]) -> list[str]:
    return [
        f"'{step.name}' has no sample_input that is JSON, so its code cannot be tried. Set sample_input too."
        for step in plan.steps if step.name in only and step.sample_input is None
    ]


# -- what the person has to know ----------------------------------------------------------------


def new_makers(saved: Graph, made: Made, known: Known) -> Plan:
    """The steps that make an image or a video, and did not, or not with this model and these options."""
    own = field_of("agent", "makes")
    return Plan.model_construct(steps=[
        step_of(made.graph, node_id, known) for node_id in made.graph.nodes
        if made.graph.kind(node_id) == "agent" and (now := _value(made.graph, node_id, own, known)) and now != _value(saved, node_id, own, known)
    ])


def notes_on_changes(saved: Graph, made: Made, known: Known, tools: list[CatalogueEntry], *, has_decision_model: bool) -> list[str]:
    """What is left to do, read from the steps as they are after all changes."""
    graph, new_code = made.graph, _with_new(saved, made, known, "code")
    steps, quiet = [], set()
    for node_id, node in graph.nodes.items():
        name, added = graph.names[node_id], made.added.get(node_id)
        if name in new_code:
            steps.append(Code.model_construct(name=name, next="End"))
        elif kind_of(node) != "agent":
            steps += [added.model_copy(update={"name": name})] if added and kind_of(node) != "code" else []
        else:
            has, asks = tools_in(node, graph.with_steps(known)), guards_in(node, graph.with_steps(known))
            if added:
                has_store = bool(_value(graph, node_id, field_of("agent", "knowledge_store"), known))
                steps.append(added.model_copy(update={
                    "name": name, "tools": has, "only_reads": added.only_reads and not asks,
                    "needs_knowledge": added.needs_knowledge and not has_store,
                }))
                quiet |= {(name, tool) for tool in has if tool not in asks}
            elif new := set(asks) - set(guards_in(saved.nodes[node_id], saved.with_steps(known))):
                steps.append(Agent.model_construct(name=name, tools=sorted(new), next="End"))
    return notes_for_user(Plan.model_construct(steps=steps), tools, has_decision_model=has_decision_model, quiet=quiet)


def claims_on_changes(saved: Graph, made: Made, known: Known, tools: list[CatalogueEntry]) -> list[dict[str, Any]]:
    """Where less is asked of a person than before, or something new may act or is paid. Each is to be confirmed."""
    return [
        {"step": step, "tools": own, "text": text}
        for step, own, text in [*_claims_on_ways(saved, made, known), *_claims_on_tools(saved, made, known, tools)]
    ]


_Claim = tuple[str, list[str], str]  # the name of the step, the tools, and the sentence


def _claims_on_ways(saved: Graph, made: Made, known: Known) -> list[_Claim]:
    graph, found = made.graph, []
    for node_id, node in saved.nodes.items():
        if node_id not in graph.nodes and kind_of(node) == "approval":
            found.append((saved.names[node_id], [], f"The approval '{saved.names[node_id]}' is removed. Nobody is asked there any more."))

    now, before = as_plan(graph, known), as_plan(saved, known)
    if not (now and before) and set(graph.arrows) != set(saved.arrows) and (_asks_anybody(saved, known) or _asks_anybody(graph, known)):
        found.append((saved.name, [], COMPARE))
    free = without_approval(now) if now else {key_of(name) for name in graph.names.values()}
    waited = _waits_for(saved, before) if before else {}
    waits = _waits_for(graph, now) if now else {}
    can_run = reached(now) if now else free
    was_asked = reached(before) - without_approval(before) if before else set()
    for node_id, name in graph.names.items():
        if node_id not in saved.nodes or graph.kind(node_id) in ("approval", "start", "end", "trigger") or key_of(name) not in can_run:
            continue
        if key_of(name) in free and key_of(saved.names[node_id]) in was_asked:
            found.append((name, [], f"'{name}' can now run without an approval. Before, a person had to approve first."))
            continue
        for approval_id, behind in waited.items():
            if key_of(saved.names[node_id]) in behind and key_of(name) not in waits.get(approval_id, ()):
                asked = graph.names.get(approval_id, saved.names[approval_id])
                found.append((name, [], f"'{name}' no longer waits for the approval '{asked}'."))
    return found + [(step.name, [], paid_without_approval(step)) for step in new_makers(saved, made, known).steps if key_of(step.name) in free]


def _asks_anybody(graph: Graph, known: Known) -> bool:
    return any(
        kind_of(node) == "approval" or guards_in(node, graph.with_steps(known)) or interrupts_of(node)
        or saved_at(node, ("config", "gate_config", "enabled")) for node in graph.nodes.values()
    )


def _waits_for(graph: Graph, plan: Plan) -> dict[str, set[str]]:
    """By the id of each approval: the keys of the steps that a run reaches only after a yes there."""
    everywhere = reached(plan)
    return {
        node_id: everywhere - reached(plan, {key_of(name)}) for node_id, name in graph.names.items() if graph.kind(node_id) == "approval"
    }


def _claims_on_tools(saved: Graph, made: Made, known: Known, tools: list[CatalogueEntry]) -> list[_Claim]:
    """Also of a new step, and of one that was changed after it was added."""
    graph, found = made.graph, []
    for node_id, node in graph.nodes.items():
        if kind_of(node) != "agent":
            continue
        name, added = graph.names[node_id], made.added.get(node_id)
        has, asks = tools_in(node, graph.with_steps(known)), guards_in(node, graph.with_steps(known))
        had = tools_in(saved.nodes[node_id], saved.with_steps(known)) if not added else []
        asked = guards_in(saved.nodes[node_id], saved.with_steps(known)) if not added else []
        if quiet := [tool for tool in asked if tool in has and tool not in asks]:
            found.append((name, quiet, f"Actions of {_quoted(quiet)} in '{name}' no longer wait for an approval."))
        if not added and not interrupts_of(node) and _others_listed(saved.nodes[node_id], asked, known) - switched_on(node):
            found.append((name, [], f"Some actions in '{name}' waited for an approval only as a deep agent. They no longer wait for an approval."))
        if new := _outside([tool for tool in has if tool not in had and tool not in asks], tools):
            found.append((name, new, (
                f"The plan says that {_quoted(new)} only reads in '{name}'. Nothing makes sure of that." if added and added.only_reads else
                f"{_quoted(new)}, new in '{name}', may act on real accounts and does not wait for an approval."
            )))
    return found


def _others_listed(node: dict[str, Any], asked: list[str], known: Known) -> set[str]:
    """What the list of a deep agent has besides the tools that ask: one function of a tool, or one of two tools with one name."""
    entries = saved_at(node, ("config", "skills")) or []
    return set(interrupts_of(node)) - {tool_key(entry) for entry in entries if tool_name(entry, known) in asked} - set(asked)


def _outside(names: list[str], tools: list[CatalogueEntry]) -> list[str]:
    return outside_tools(Agent.model_construct(tools=names), tools)


def _quoted(names: list[str]) -> str:
    return " and ".join(f"'{name}'" for name in names)


# -- what the person has to do ------------------------------------------------------------------


def items_of(saved: Graph, made: Made, known: Known, tools: list[CatalogueEntry]) -> list[dict[str, Any]]:
    """All that differs, in an order in which a person can do it, and may stop after each item. What is so already is not in it.

    New steps, of which no arrow is there yet. Then the arrows that go, what the tools may do, and only then the new arrows: so each
    state between has only ways of the old or of the new workflow, and nothing acts or is paid before its approval. Then the fields,
    where the new Decisions lead, the names, and what is removed. Up to its new name each step has its old one in every item.
    """
    seen = {**made.graph.names, **saved.names}
    then, now, whys = replace(saved, names=seen), replace(made.graph, names=seen), made.whys
    of_tools, fields, targets, names = [], [], [], []
    for node_id in now.nodes:
        is_new = node_id in made.added
        for own, label, before, after in _differences(then, now, node_id, known, tools):
            if is_new and own.key not in TARGETS:
                continue  # in ``_to_fill_in``
            why = whys.get((node_id, own.key)) or (whys.get((node_id, "tools")) if own.tab == "skills" else "") or whys.get(node_id, "")
            place = names if own.key == "name" else targets if is_new else of_tools if own.tab == "skills" else fields
            place.append(_item(
                "change", None if is_new else node_id, seen[node_id], now.nodes[node_id], why,
                tab=own.tab, key=own.key, field=label, before=before, after=after,
            ))
    gone, new = _arrows(then, now, made)
    return [
        *(
            _item("change_workflow", None, saved.name, None, whys["workflow", key], key=key, field=label,
                  before=getattr(saved, key) or None, after=getattr(now, key))
            for key, label in (("name", "Name"), ("description", "Description")) if getattr(saved, key) != getattr(now, key)
        ),
        *(
            _item("add_step", None, seen[node_id], now.nodes[node_id], whys[node_id], details=_to_fill_in(now, node_id, known, tools))
            for node_id in made.added
        ),
        *gone, *of_tools, *new, *fields, *targets, *names,
        *(
            _item("remove_step", node_id, name, saved.nodes[node_id], whys.get(node_id, ""))
            for node_id, name in saved.names.items() if node_id not in now.nodes
        ),
    ]


def _item(action: str, node_id: str | None, step: str, node: dict[str, Any] | None, why: str, **more: Any) -> dict[str, Any]:
    return {
        "action": action, "node_id": node_id, "step": step, "node_type": node["node_type"] if node else None,
        "kind": kind_of(node) if node else None, "tab": None, "key": None, "field": None, "before": None, "after": None,
        "why": why, "details": None, **more,
    }


def _value(graph: Graph, node_id: str, own: EditorField, known: Known) -> Any:
    return read(graph.nodes[node_id], own, graph.with_steps(known)) if node_id in graph.nodes else None


def _shown(graph: Graph, node_id: str, own: EditorField, known: Known) -> list[tuple[str, str | None]]:
    """What the editor shows of a field, with its label. A rule and the approval of a tool are each a field there."""
    value = _value(graph, node_id, own, known)
    if own.key == "rules":
        return [(f"{own.label} {number}", rule_as_shown(rule)) for number, rule in enumerate(value or [], 1)]
    if own.key == "tools_that_ask":
        tools = tools_in(graph.nodes[node_id], graph.with_steps(known)) if node_id in graph.nodes else []
        return [(f"{_GUARD}{tool}, {own.label}", "On" if tool in value else "Off") for tool in tools]
    if own.key == "makes" and not value and node_id in graph.nodes:  # the editor shows any model that somebody has chosen
        return [(own.label, model_name(graph.nodes[node_id], graph.with_steps(known)))]
    return [(own.label, as_shown(own, value))]


def fields_shown(graph: Graph, node_id: str, known: Known) -> dict[str, str | None]:
    """All fields of a step by their labels, as the editor shows them."""
    return dict(pair for own in FIELDS[graph.kind(node_id)] for pair in _shown(graph, node_id, own, known))


def _differences(
    then: Graph, now: Graph, node_id: str, known: Known, tools: list[CatalogueEntry],
) -> list[tuple[EditorField, str, str | None, str | None]]:
    found = []
    hidden = _hidden(now.nodes[node_id])
    for own in FIELDS[now.kind(node_id)]:
        if own.key in hidden:
            continue
        before, after = dict(_shown(then, node_id, own, known)), dict(_shown(now, node_id, own, known))
        for label in dict.fromkeys([*before, *after]):
            old, new = before.get(label), after.get(label)
            if own.key == "tools_that_ask" and (new is None or (old is None and new == "Off" and not _outside([_tool_of(label)], tools))):
                continue  # it goes with its tool, or is one that need not ask
            if old != new:
                found.append((own, label, old, new))
    return found


def _to_fill_in(graph: Graph, node_id: str, known: Known, tools: list[CatalogueEntry]) -> list[dict[str, Any]]:
    """What differs from a new step of the editor. None: empty the field. Where a Decision leads comes when all steps are there."""
    hidden = _hidden(graph.nodes[node_id])
    return [
        {"tab": own.tab, "key": own.key, "field": label, "value": value}
        for own in FIELDS[graph.kind(node_id)] if own.key not in TARGETS | hidden for label, value in _shown(graph, node_id, own, known)
        if value != as_shown(own, own.prefilled if own.prefilled is not None else own.default)
        and (own.key != "tools_that_ask" or value == "On" or _outside([_tool_of(label)], tools))
    ]


def _hidden(node: dict[str, Any]) -> frozenset[str]:
    return HIDDEN_BY_MODE.get(saved_at(node, ("config", "execution_mode")), frozenset())


def _tool_of(label: str) -> str:
    return label.removeprefix(_GUARD).rpartition(",")[0]


def _arrows(then: Graph, now: Graph, made: Made) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Those that go and those that come. Those that leave a removed step go with it: nothing leads there any more."""
    def items(action: str, arrows: list[tuple[str, str, str | None]]) -> list[dict[str, Any]]:
        found = []
        for source, target, condition in arrows:
            text = f"{now.names[source]} → {now.names[target]}{f' ({condition})' if condition else ''}"
            whys = made.whys
            why = whys.get((source, target, condition)) or whys.get((source, target, None)) or whys.get(target) or whys.get(source, "")
            found.append(_item(
                action, source if source in then.nodes else None, now.names[source], now.nodes[source], why,
                **{"after" if action == "add_arrow" else "before": text},
                details={"from": now.names[source], "to": now.names[target], "condition": condition},
            ))
        return found

    return (
        items("remove_arrow", [arrow for arrow in then.arrows if arrow not in now.arrows and arrow[0] in now.nodes]),
        items("add_arrow", [arrow for arrow in now.arrows if arrow not in then.arrows]),
    )


# -- the last changes, for the next message -----------------------------------------------------


def last_changes(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What was proposed last. Whether it is done says the saved workflow."""
    return [{key: _short(item[key]) for key in ("action", "step", "field", "after", "details") if item.get(key)} for item in items]


def _short(value: Any) -> Any:
    if isinstance(value, list):
        return [{**own, "value": _short(own["value"])} for own in value]
    return value if not isinstance(value, str) or len(value) <= _MAX_TOLD else f"{value[:_MAX_TOLD]} (The rest is left out.)"
