"""Changes of a saved workflow, as a model writes them, tried on a copy in memory. Nothing here writes to a workflow."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, ValidationError

from app.features.agents.tool_catalogue import CatalogueEntry, free_when_off
from app.features.templates.catalogue import LOGO, find_artifact
from app.features.templates.catalogue import name_problem as artifact_problem
from app.features.workflow.arrows import ONE_ARROW_TYPES, has_supervisor
from app.features.workflow_planner.builder import SHOW_WHAT_WAS_MADE, key_of_tool, last_after_media, outside_tools, skills_of, step_node
from app.features.workflow_planner.checks import artifact_problems, model_problems, tool_problems
from app.features.workflow_planner.editor_fields import (
    FIELDS, HIDDEN_BY_MODE, IN_THE_CHAT, OF_A_LINKED, STEP_FIELDS, EditorField, Known, app_channels, artifacts_in, checked, field_of, makes_in,
    read, saved_at, sample_text, tool_key, tool_name, tools_in,
)
from app.features.workflow_planner.media import maker_of, read_options
from app.features.workflow_planner.plan import (
    END, Agent, Approval, LongText, Name, Part, Plan, PlanRefusedError, Sentence, Shared, SharedAgent, Step, ToolName, key_of, name_problem,
    place_of, way_problems, why_of,
)
from app.features.workflow_planner.saved_workflow import Arrow, Graph, as_plan
from app.features.workflow_planner.shared_agents import agent_problem, find_agent, shared
from app.models.agent_link import INSTRUCTIONS, LINK, link_of, of_the_agent, unlinked, with_agent

MAX_CHANGES = 60
_MAX_PROBLEMS = 20
_CONTROL = ("start", "end", "trigger")
_MAX_NAME = 200  # of the workflow
_ONLY_BY_HAND = {END: "End", key_of("Start"): "Start"}
_NO_ANSWERS = (
    "This workflow has a supervisor, so no arrow in it can be for approved or rejected, and no approval can be added here. "
    "Say so, and that a person changes this in the editor."
)


class SetField(Part):
    """Give a field of a step a new value. The whole value, also when only a part of it changes"""

    do: Literal["set"]
    step: ToolName
    field: ToolName
    value: Any = None
    why: Sentence


class AddStep(Part):
    """A new step with the arrows that leave it. Another change must lead to it"""

    do: Literal["add_step"]
    step: Step


class RemoveStep(Part):
    """Its arrows go with it"""

    do: Literal["remove_step"]
    step: ToolName
    why: Sentence


class AddArrow(Part):
    """Takes the place of the arrow that a step has, when it can have only one"""

    do: Literal["add_arrow"]
    from_step: ToolName
    to_step: ToolName
    condition: Literal["approved", "rejected"] | None = Field(None, description="Only from an approval")
    why: Sentence


class RemoveArrow(Part):
    do: Literal["remove_arrow"]
    from_step: ToolName
    to_step: ToolName
    condition: Literal["approved", "rejected"] | None = None
    why: Sentence


class ChangeWorkflow(Part):
    """The name or the description of the workflow itself"""

    do: Literal["change_workflow"]
    field: Literal["name", "description"]
    value: LongText
    why: Sentence


Change = Annotated[SetField | AddStep | RemoveStep | AddArrow | RemoveArrow | ChangeWorkflow, Field(discriminator="do")]
_CHANGES = TypeAdapter(list[Change])


def changes_schema() -> dict[str, Any]:
    return _CHANGES.json_schema()


def check_changes(data: Any) -> list[Change]:
    """The changes in what a model wrote, which ``MAX_ANSWER`` has bounded already."""
    if not isinstance(data, list):
        raise PlanRefusedError(["changes is not a list."])
    if len(data) > MAX_CHANGES:
        raise PlanRefusedError([f"There are {len(data)} changes, and at most {MAX_CHANGES} are possible."])
    try:
        return _CHANGES.validate_python(data)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_input=False, include_context=False)
        raise PlanRefusedError([_sentence(error) for error in errors[:_MAX_PROBLEMS]]) from None


def _sentence(error: dict[str, Any]) -> str:
    number, *where = error["loc"]
    if where[:2] == ["add_step", "step"]:
        del where[2:3]  # the kind of the step
    return f"Change {number + 1}{': ' * (len(where) > 1)}{place_of(where[1:])}{why_of(error)}."


# -- on a copy ----------------------------------------------------------------------------------


@dataclass
class Made:
    """The workflow with its changes, and why each was made: by the step, the field of a step, or the arrow."""

    graph: Graph
    whys: dict[Any, str] = field(default_factory=dict)
    added: dict[str, Step] = field(default_factory=dict)  # by the id that the new step has in ``graph``
    problems: list[str] = field(default_factory=list)
    asked_in_chat: list[tuple[str, str]] = field(default_factory=list)  # a step, and an app in it that somebody may want reviewers for


def apply_changes(
    changes: list[Change], saved: Graph, known: Known, tools: list[CatalogueEntry], cut: set[tuple[str, str]],
) -> Made:
    """``cut`` are the fields that the model has not read whole. With ``problems`` the workflow is not finished."""
    made = Made(replace(saved, nodes=deepcopy(saved.nodes), arrows=list(saved.arrows), names=dict(saved.names)))
    return _Work(made, saved, known, tools, cut).do(changes)


class _Work:
    def __init__(self, made: Made, saved: Graph, known: Known, tools: list[CatalogueEntry], cut: set[tuple[str, str]]) -> None:
        self.made, self.graph, self.problems = made, made.graph, made.problems
        self.saved, self.known, self.tools, self.cut = saved, known, tools, cut
        self.supervised = has_supervisor(list(saved.nodes.values()))

    def do(self, changes: list[Change]) -> Made:
        """The order of the model does not matter: a rule can name a step that is only added after it."""
        def of(*kinds: type) -> list[Any]:
            return [change for change in changes if isinstance(change, kinds)]

        for change in of(ChangeWorkflow):
            if change.field == "name" and len(change.value) > _MAX_NAME:
                self.problems.append(f"The name of the workflow has more than {_MAX_NAME} characters. Choose a shorter one.")
            setattr(self.graph, change.field, change.value)
            self.made.whys["workflow", change.field] = change.why
        fields = sorted(of(SetField), key=lambda change: {"shared_agent": 0, "tools": 1}.get(change.field, 2))
        renames = [change for change in fields if change.field == "name" and self._id(change.step)]
        for change in renames:  # first: a new step may lead to a new name
            self._set(change)
        self._add_steps(of(AddStep))
        self._one_value_each(fields, of(ChangeWorkflow))
        for change in fields:
            if change not in renames:
                self._set(change)
        self._nothing_hidden_is_set(fields)
        for change in of(RemoveArrow):
            if ends := self._ends(change):
                self.graph.arrows = [
                    arrow for arrow in self.graph.arrows if arrow[:2] != ends or change.condition not in (None, arrow[2])
                ]
                self._note((*ends, change.condition), change.why)
        for change in of(AddArrow):
            if ends := self._ends(change):
                is_approval = self.graph.kind(ends[0]) == "approval"
                if self.supervised and is_approval and change.condition:
                    self.problems.append(_NO_ANSWERS)
                elif not self.supervised and is_approval and not change.condition:
                    self.problems.append(f"Say in condition whether the arrow from '{change.from_step}' is for approved or for rejected.")
                else:
                    self._lead((*ends, change.condition if is_approval else None), change.why)
        for change in of(RemoveStep):
            self._remove(change)
        if not self.problems:
            self._arrows_follow_the_targets()
            self._only_the_targets_lead(of(AddArrow, RemoveArrow))
            self._nobody_is_left_alone()
            self._show_media()
        return self.made

    def _id(self, name: str) -> str | None:
        """By its name before the changes, or its new one."""
        found = self.saved.id_of(name) or self.graph.id_of(name)
        return found if found in self.graph.nodes else None

    def _step(self, name: str) -> str | None:
        if not (node_id := self._id(name)):
            self.problems.append(_only_by_hand(name) or f"There is no step '{name}'. The steps are: {', '.join(self.graph.names.values())}.")
        return node_id

    def _note(self, what: Any, why: str) -> None:
        self.made.whys[what] = why

    # steps

    def _add_steps(self, changes: list[AddStep]) -> None:
        ids = {key_of(name): node_id for names in (self.saved.names, self.graph.names) for node_id, name in names.items()}
        new: dict[str, Step] = {}
        for number, change in enumerate(changes, 1):
            step = change.step
            if self.supervised and isinstance(step, Approval):
                self.problems.append(_NO_ANSWERS)
                continue
            if problem := self._problem_with_name(step.name):
                self.problems.append(problem)
                continue
            new[f"new-{number}"] = step
            ids[key_of(step.name)] = f"new-{number}"
            self.graph.names[f"new-{number}"] = step.name
        for node_id, step in new.items():
            problems = way_problems(step, ids.keys() | {END})
            if END not in ids and any(key_of(name) == END for name, _ in step.ways()):
                problems.append(_only_by_hand("End"))
            if isinstance(step, Agent):
                alone = Plan.model_construct(steps=[step])
                problems += [*tool_problems(alone, self.tools), *artifact_problems(alone, self.known.artifacts)]
                problems += model_problems(step.name, step.makes, self.known.makers) if step.makes else []
            elif isinstance(step, SharedAgent):
                if problem := agent_problem(step.name, step.agent, self.known):
                    problems.append(problem)
                else:
                    step = shared(step, self.known)
            if problems:
                self.problems += problems
                continue
            self.graph.nodes[node_id] = step_node(step, ids, self.tools, self.known.makers, self.known.artifacts, shows_media=False)
            if isinstance(step, Shared):
                self.graph.nodes[node_id]["config"] = with_agent(step.own, step.of_agent)
            self.made.added[node_id] = step
            self._note(node_id, step.why)
            for name, condition in dict.fromkeys(step.ways()):
                self.graph.arrows.append((node_id, ids[key_of(name)], condition))

    def _problem_with_name(self, name: str, own: str | None = None) -> str:
        if problem := name_problem(name):
            return problem
        if {self._id(name), self.graph.id_of(name)} - {None, own}:
            return f"There is a step '{name}' already. Change that one with set, or give the new one another name."
        return ""

    def _remove(self, change: RemoveStep) -> None:
        if not (node_id := self._step(change.step)):
            return
        if self.graph.kind(node_id) in _CONTROL:
            self.problems.append(f"'{change.step}' cannot be removed: every workflow needs it.")
            return
        del self.graph.nodes[node_id], self.graph.names[node_id]
        self.graph.arrows = [arrow for arrow in self.graph.arrows if node_id not in arrow[:2]]
        self._note(node_id, change.why)

    # arrows

    def _ends(self, change: AddArrow | RemoveArrow) -> tuple[str, str] | None:
        source, target = self._step(change.from_step), self._step(change.to_step)
        if not source or not target:
            return None
        if source == target or self.graph.kind(source) == "end" or self.graph.kind(target) in ("start", "trigger"):
            self.problems.append(f"No arrow can lead from '{change.from_step}' to '{change.to_step}'.")
            return None
        return source, target

    def _lead(self, arrow: Arrow, why: str) -> None:
        """A step that can have one arrow only gets this one in the place of the other."""
        source, _, condition = arrow
        node_type = self.graph.nodes[source]["node_type"]
        if not self.supervised:
            self.graph.arrows = [
                own for own in self.graph.arrows
                if own[0] != source or not (
                    node_type in ONE_ARROW_TYPES or (node_type == "human" and (condition is None or own[2] in (None, condition)))
                )
            ]
        if arrow not in self.graph.arrows:
            self.graph.arrows.append(arrow)
        self._note(arrow, why)
        self.made.whys.setdefault(source, why)

    def _decisions(self) -> list[tuple[str, dict[str, Any], bool]]:
        """With their ids, and whether rules decide."""
        kinds = {node_id: self.graph.kind(node_id) for node_id in self.graph.nodes}
        return [(own, self.graph.nodes[own], kind == "rule_decision") for own, kind in kinds.items() if kind in ("rule_decision", "model_decision")]

    def _arrows_follow_the_targets(self) -> None:
        """The arrows of a Decision by rules are those of its rules, and an unsure one needs a way too."""
        for node_id, node, by_rules in self._decisions():
            now, before = _targets(node), _targets(self.saved.nodes.get(node_id))
            if gone := [self.saved.names[own] for own in now if own not in self.graph.nodes and own in self.saved.nodes]:
                self.problems.append(f"'{self.graph.names[node_id]}' still leads to '{gone[0]}', which is removed. Change that too.")
                continue
            if now == before:
                continue
            if by_rules:
                self.graph.arrows = [arrow for arrow in self.graph.arrows if arrow[0] != node_id or arrow[1] in now or arrow[1] not in before]
            has = {arrow[1] for arrow in self.graph.arrows if arrow[0] == node_id}
            self.graph.arrows += [(node_id, own, None) for own in now if own in self.graph.nodes and own not in has]
            self.made.whys.update({(node_id, own, None): self.made.whys.get(node_id, "") for own in {*now, *before}})

    def _only_the_targets_lead(self, changes: list[AddArrow | RemoveArrow]) -> None:
        """No arrow of a Decision is changed against what it says itself."""
        decisions = {node_id: (_targets(node), by_rules) for node_id, node, by_rules in self._decisions()}
        for change in changes:
            targets, by_rules = decisions.get(self._id(change.from_step), (None, False))
            if targets is None:
                continue
            leads = self._id(change.to_step) in targets
            if leads if isinstance(change, RemoveArrow) else by_rules and not leads:
                self.problems.append(
                    f"Where '{change.from_step}' leads is said by its {'rules and otherwise' if by_rules else 'when_unsure'}. "
                    "Change those with set: their arrows follow by themselves."
                )

    def _nobody_is_left_alone(self) -> None:
        now = {arrow[0] for arrow in self.graph.arrows}
        for node_id in dict.fromkeys(arrow[0] for arrow in self.saved.arrows):
            if node_id in self.graph.nodes and node_id not in now:
                self.problems.append(f"'{self.graph.names[node_id]}' has no next step any more. Add an arrow that leaves it.")

    def _show_media(self) -> None:
        """Who ends a run in which an image is made now is told to show it, as in a new workflow."""
        now, before = as_plan(self.graph, self.known), as_plan(self.saved, self.known)
        ended = {self.saved.id_of(step.name) for step in last_after_media(before)} if before else set()
        for step in last_after_media(now) if now else []:
            node_id = self.graph.id_of(step.name)
            config = self.graph.nodes[node_id]["config"]
            own = field_of("agent", "instructions" if link_of(config) else "constraints")
            told = (config.get(INSTRUCTIONS) if link_of(config) else step.constraints) or ""
            if node_id in ended or SHOW_WHAT_WAS_MADE in told:
                continue
            self._write(node_id, own, " ".join(filter(None, (told, SHOW_WHAT_WAS_MADE))))
            self.made.whys.setdefault((node_id, own.key), "The person sees only the last answer, so it has to show what was made.")

    # fields

    def _set(self, change: SetField) -> None:
        if not (node_id := self._step(change.step)):
            return
        kind, name = self.graph.kind(node_id), self.graph.names[node_id]
        own = field_of(kind, change.field)
        if own is None:
            has = ", ".join(known.key for known in FIELDS[kind]) or "none"
            self.problems.append(
                f"'{name}' ({kind}) has no field '{change.field[:60]}' that can be changed here. It has: {has}. "
                "Say in words where a person changes anything else."
            )
        elif kind == "agent" and (problem := self._problem_with_link(node_id, own.key)):
            self.problems.append(problem)
        elif (node_id, own.key) in self.cut:
            self.problems.append(f"'{name}': {own.key} is too long to be shown whole, so it cannot be changed here. Say in words what to change in it.")
        else:
            try:
                value = checked(kind, own, change.value)
            except ValidationError as exc:
                error = exc.errors(include_url=False, include_input=False, include_context=False)[0]
                if error["type"] == "string_too_long" and own.takes is not Name:
                    self.problems.append(
                        f"'{name}': this {own.key} is longer than what can be proposed here. Take nothing out of it for that. "
                        "Say in words what the person changes in it."
                    )
                    return
                place = place_of([own.key, *error["loc"]])
                self.problems.append(f"'{name}': {place}{why_of(error)}.")
                return
            except ValueError as exc:
                self.problems.append(f"'{name}': {own.key} {exc}.")
                return
            if problems := self._write(node_id, own, value):
                self.problems += problems
                return
            self._note((node_id, own.key), change.why)
            self.made.whys.setdefault(node_id, change.why)

    def _problem_with_link(self, node_id: str, key: str) -> str:
        """A step with a shared agent has the fields of the agent, which no change of a workflow can change."""
        node, name = self.graph.nodes[node_id], self.graph.names[node_id]
        if not link_of(node["config"]):
            return f"'{name}' has no shared agent, so it has no instructions. Set task or constraints." if key == "instructions" else ""
        if key in OF_A_LINKED:
            return ""
        agent = read(node, field_of("agent", "shared_agent"), self.known)
        return (
            f"'{name}' shares the agent '{agent}', which gives its {key}. Set instructions for what only this step needs. Or say that a person "
            "changes the agent, for all steps that share it. Set shared_agent to null first only when this step should go its own way."
        )

    def _one_value_each(self, fields: list[SetField], of_workflow: list[ChangeWorkflow]) -> None:
        """The second one would work on what the first has left: a tool that goes and comes back has lost its settings."""
        times = Counter([
            *(((self.graph.names.get(node_id) if (node_id := self._id(change.step)) else change.step), change.field) for change in fields),
            *((None, change.field) for change in of_workflow),
        ])
        self.problems += [
            f"There is more than one new value for {field[:60]} of {f"'{step}'" if step else 'the workflow'}. Send one change with the value that it has at the end."
            for (step, field), number in times.items() if number > 1
        ]

    def _nothing_hidden_is_set(self, changes: list[SetField]) -> None:
        for change in changes:
            node = self.graph.nodes.get(self._id(change.step) or "")
            mode = saved_at(node, ("config", "execution_mode")) if node else None
            if change.field == "logo_placement" and node and not (
                (makes_in(node, self.known) or {}).get("kind") == "image" and any(own["category"] == LOGO for own in artifacts_in(node, self.known))
            ):
                self.problems.append(f"'{change.step}': logo_placement does nothing without a logo in templates and a model that makes images.")
            if change.field in HIDDEN_BY_MODE.get(mode, ()):
                self.problems.append(f"'{change.step}': {change.field} does nothing in the mode {mode}, and the editor does not show it. Leave it out.")

    def _write(self, node_id: str, own: EditorField, value: Any) -> list[str]:
        node, name = self.graph.nodes[node_id], self.graph.names[node_id]
        config = node["config"]
        match own.key:
            case "name":
                if problem := self._problem_with_name(value, node_id):
                    return [problem]
                self.graph.names[node_id] = value
            case "shared_agent":
                return self._write_link(node, name, value)
            case "instructions":
                node["config"] = with_agent({**config, INSTRUCTIONS: value}, of_the_agent(config))
                return []
            case "tools":
                return self._write_tools(node_id, value)
            case "templates":
                return self._write_templates(node_id, value)
            case "logo_placement":
                value = value.model_dump()
            case "tools_that_ask":
                return self._write_guards(node_id, value)
            case "makes":
                if problems := model_problems(name, value, self.known.makers):
                    return problems
                maker = maker_of(value, self.known.makers)
                config["llm_config"] = {**maker.saved, "media_options": read_options(maker, value.options)[0]}
                return []
            case "knowledge_store":
                store = next((key for key, known in self.known.stores.items() if known.casefold() == (value or "").casefold()), None)
                if value and not store:
                    return [f"'{name}': there is no knowledge store '{value}'. There are: {', '.join(self.known.stores.values()) or 'none'}."]
                config.pop("rag_config", None) if not store else config.update(
                    rag_config={"top_k": 5, "use_graph": True, "use_vector": True, **(config.get("rag_config") or {}), "rag_store_id": store},
                )
                return []
            case "rules":
                targets = [self._step(rule.next) for rule in value]
                if None not in targets:
                    config["conditions"] = [
                        {"field": rule.field, "operator": rule.operator, "value": rule.value, "target": target}
                        for rule, target in zip(value, targets, strict=True)
                    ]
                return []
            case "sample_input":
                value = sample_text(value)
            case key if key in STEP_FIELDS:
                value = self._step(value)
        *path, last = own.path
        place = node
        for part in path:
            if not isinstance(place.get(part), dict):
                place[part] = {}
            place = place[part]
        if isinstance(value, str) and value == str(place.get(last) or "").strip():
            return []  # a plan has no space around its texts
        place[last] = value
        if own.key == "code":
            config["approved_code_hash"] = None  # as the editor does
        return []

    def _write_link(self, node: dict[str, Any], name: str, agent: str | None) -> list[str]:
        config, link = node["config"], link_of(node["config"])
        if agent is None:
            if link and link.get("missing"):
                return [f"'{name}': its agent was deleted, so the step has no fields of its own. Name another agent, or replace the step."]
            node["config"] = unlinked(config)
            return []
        if problem := agent_problem(name, agent, self.known):
            return [problem]
        [row] = find_agent(agent, self.known)
        if not link or str(link["agent_id"]) != str(row["id"]):  # else it stays on its version
            node["config"] = with_agent({**config, LINK: {"agent_id": str(row["id"]), "version": None}}, row.get("config") or {})
        return []

    def _write_tools(self, node_id: str, names: list[str]) -> list[str]:
        """Those that it has stay as they are, also when two here have the same name."""
        node, known = self.graph.nodes[node_id], self.graph.with_steps(self.known)
        config = node["config"]
        wanted = {" ".join(name.split()).casefold() for name in names}
        kept = [entry for entry in config.get("skills") or [] if tool_name(entry, known).casefold() in wanted]
        there = {tool_name(entry, known).casefold() for entry in kept}
        new = Agent.model_construct(
            name=self.graph.names[node_id], tools=[name for name in names if " ".join(name.split()).casefold() not in there],
        )
        if problems := tool_problems(Plan.model_construct(steps=[new]), self.tools):
            return problems
        config["skills"] = kept + [tool for tool in skills_of(new, self.tools) if tool_name(tool, known).casefold() not in there]
        left = {tool_key(entry) for entry in config["skills"]}
        for settings in ("skill_approval_configs", "tool_configs"):
            if isinstance(config.get(settings), dict):
                config[settings] = {key: value for key, value in config[settings].items() if key in left}
        self._switch_on(config, set(outside_tools(new, self.tools)))
        return []

    def _write_templates(self, node_id: str, names: list[str]) -> list[str]:
        """Those that it has stay as they are, also when two here have the same name."""
        node = self.graph.nodes[node_id]
        has = artifacts_in(node, self.known)
        found = [find_artifact(name, has) or find_artifact(name, self.known.artifacts) for name in names]
        if problems := [
            f"'{self.graph.names[node_id]}': {problem}" for name in names
            if not find_artifact(name, has) and (problem := artifact_problem(name, self.known.artifacts))
        ]:
            return problems
        node["config"]["template_ids"] = list(dict.fromkeys(str(artifact["id"]) for own in found for artifact in own))
        return []

    def _write_guards(self, node_id: str, names: list[str]) -> list[str]:
        node, known = self.graph.nodes[node_id], self.graph.with_steps(self.known)
        config, wanted = node["config"], {key_of_tool(name) for name in names}
        keys: dict[str, set[str]] = {}  # two tools can have one name
        for entry in config.get("skills") or []:
            keys.setdefault(key_of_tool(tool_name(entry, known)), set()).add(tool_key(entry))
        if missing := [name for name in names if key_of_tool(name) not in keys]:
            return [f"'{self.graph.names[node_id]}' has no tool '{missing[0]}', so it cannot ask before it uses it. It has: {', '.join(tools_in(node, known)) or 'none'}."]
        # Where only one of two asks, the step reads as one that does not. So nobody meant to switch that one off.
        asked = {key_of_tool(name) for name in read(node, field_of("agent", "tools_that_ask"), known)}
        in_the_chat = {key_of_tool(name): known.apps[name] for name, channel in app_channels(node, known).items() if channel == IN_THE_CHAT}
        if always := [app["name"] for name, app in in_the_chat.items() if name in asked - wanted and not free_when_off(app)]:
            return [
                f"'{self.graph.names[node_id]}': '{always[0]}' always asks a person before it changes something, and nobody can turn that off. "
                "Keep it in tools_that_ask, and say so."
            ]
        off = set().union(*(keys[name] for name in asked - wanted))
        guards = config.get("skill_approval_configs") or {}
        config["skill_approval_configs"] = {**guards, **{key: {**(guards.get(key) or {}), "enabled": False} for key in sorted(off)}}
        # An app that asks in the chat goes on doing so, and the person reads how to choose reviewers. Whether that was wanted, or the
        # model has only named it beside another tool, cannot be known here.
        self._switch_on(config, set().union(*(keys[name] for name in wanted - in_the_chat.keys())))
        self.made.asked_in_chat += [
            (node_id, app) for app, channel in app_channels(node, known).items() if channel == IN_THE_CHAT and key_of_tool(app) in wanted
        ]
        return []

    def _switch_on(self, config: dict[str, Any], keys: set[str]) -> None:
        guards = config.get("skill_approval_configs") or {}
        new = {key: {"notification_channel": "approvals_page", **(guards.get(key) or {}), "enabled": True} for key in sorted(keys)}
        config["skill_approval_configs"] = {**guards, **new}


def _only_by_hand(name: str) -> str:
    """For a step that every workflow has, when this one has not."""
    if not (missing := _ONLY_BY_HAND.get(key_of(name))):
        return ""
    return f"This workflow has no {missing} step, and no change can add it. Say in words that the person adds it in the editor first."


def _targets(node: dict[str, Any] | None) -> list[str]:
    """The ids that the rules of a Decision, or its way for unsure answers, name."""
    config = (node or {}).get("config") or {}
    if config.get("router_type") == "decision":
        found = [config.get("low_confidence_route")]
    else:
        rules = config.get("conditions")
        found = [*(rule.get("target") for rule in rules or [] if isinstance(rule, dict)), config.get("otherwise_route")]
    return list(dict.fromkeys(str(own) for own in found if own))
