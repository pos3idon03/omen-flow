"""The fields of a saved step that the workflow planner may read and propose to change, and where the editor has them.

This table is the only place that knows them: the tabs and labels are those of ``WorkflowNodeConfigTabs.tsx`` and the fields
in it. What is not in here reaches no model and no proposal: keys, addresses, channels, roles and settings of tools.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import Field as Limit
from pydantic import TypeAdapter

from app.features.agents.tool_catalogue import CatalogueEntry, asks_first
from app.features.approvals.approval_expiry import MAX_MINUTES, PERIOD_KEY
from app.features.templates.catalogue import Artifact
from app.features.templates.placement import placement_in
from app.features.tools.connected_apps.catalogue import is_connected_app
from app.features.workflow.pause_gate import guard_channel
from app.features.workflow_planner.media import Maker
from app.features.workflow_planner.plan import CodeText, Logo, LongOrEmpty, LongText, Makes, Name, Rule, Sample, ToolName
from app.models.agent_link import INSTRUCTIONS, link_of

GONE = "(deleted)"
_OPERATORS = {"equals": "is", "contains": "contains", "greater_than": "is more than", "less_than": "is less than"}
_OPTIONS = {
    "resolution": "Resolution", "aspect_ratio": "Aspect ratio", "quality": "Quality", "output_format": "Format",
    "duration": "Length in seconds", "generate_audio": "Sound",
}


@dataclass(frozen=True)
class EditorField:
    key: str  # what the model calls it
    tab: str
    label: str
    takes: Any  # the type of a new value
    path: tuple[str, ...] = ()  # where the node has it. Empty for one with its own way to be read
    choices: dict[str, str] = field(default_factory=dict)  # the values, as the editor shows them
    default: Any = None  # what the editor shows when nothing is saved
    prefilled: Any = None  # what it gives a new step, when that is something else: nodeDefaults.ts
    hint: str = ""  # for the model


@dataclass(frozen=True)
class Known:
    """The names here of what a step holds by its id."""

    steps: dict[str, str]
    tools: dict[str, str]
    stores: dict[str, str]
    models: dict[str, str]
    makers: Sequence[Maker] = ()
    artifacts: Sequence[Artifact] = ()
    agents: Mapping[str, dict[str, Any]] = field(default_factory=dict)  # the rows, by their ids
    apps: Mapping[str, CatalogueEntry] = field(default_factory=dict)  # the connected apps, by their names, if no other tool has the same


def _config(*path: str) -> tuple[str, ...]:
    return ("config", *path)


_NAME = EditorField("name", "general", "Name", Name, ("name",))
_ABOUT = EditorField("description", "general", "Description", LongText, ("description",))
OTHER = "older step"
_CHOICE = Annotated[str, Limit(max_length=40)]
_A_TEXT = "(a text of the editor)"  # that a new step has until a person writes another one, or empties the field
FIELDS: dict[str, tuple[EditorField, ...]] = {
    "agent": (
        _NAME, _ABOUT,
        EditorField(
            "shared_agent", "general", "Shared agent", ToolName | None,
            hint="name of an agent of the list, which then gives all fields but name, description and instructions. null: a copy with fields of its own",
        ),
        EditorField(
            "instructions", "general", "Instructions only for this step", LongOrEmpty, _config(INSTRUCTIONS), hint="only with a shared_agent",
        ),
        EditorField("makes", "llm", "LLM Configuration", Makes, hint="as in a new step: kind, model, options. Only for images and videos"),
        EditorField("role", "prompt", "Role", LongText, _config("prompt", "role")),
        EditorField("task", "prompt", "Execution Protocol (SOP)", LongText, _config("prompt", "task"), prefilled=_A_TEXT),
        EditorField("constraints", "prompt", "Constraints", LongOrEmpty, _config("prompt", "constraints"), prefilled=_A_TEXT),
        EditorField("structure", "prompt", "Output Structure", LongOrEmpty, _config("prompt", "structure"), prefilled=_A_TEXT),
        EditorField(
            "tools", "skills", "Select tools for this agent", Annotated[list[ToolName], Limit(max_length=50)],
            hint="all tools that it has then, by their exact names",
        ),
        EditorField(
            "tools_that_ask", "skills", "Require approval", Annotated[list[ToolName], Limit(max_length=50)],
            hint="those of its tools whose every action waits for an approval",
        ),
        EditorField(
            "templates", "templates", "Templates / Artifacts", Annotated[list[ToolName], Limit(max_length=50)],
            hint="all that it has then",
        ),
        EditorField(
            "logo_placement", "templates", "Logo", Logo, _config("logo_placement"), hint="as logo of a step",
        ),
        EditorField("knowledge_store", "knowledge", "Knowledge Graph Store", ToolName | None, hint="name of a store, or null"),
        EditorField(
            "output", "config", "Output Format", _CHOICE, _config("output_format"),
            {"text": "Text", "json": "JSON", "markdown": "Markdown"}, "text", "markdown",
        ),
        EditorField(
            "capability", "config", "Capability", _CHOICE, _config("capability"),
            {"read_only": "Read Only", "actionable": "Actionable"}, "read_only",
        ),
        EditorField(
            "execution_mode", "config", "Execution Mode", Literal["solo", "plan_execute", "deep_agent"], _config("execution_mode"),
            {"solo": "Solo Agent", "plan_execute": "Plan & Execute", "crew": "Team (Crew)", "debate": "Debate / Consensus",
             "deep_agent": "Deep Agent (Planning + Subagents)"}, "solo", hint="solo | plan_execute | deep_agent",
        ),
        EditorField("max_tool_rounds", "config", "Max Tool Rounds", Annotated[int, Limit(ge=1, le=200)], _config("max_tool_rounds"), default=30),
        EditorField("tool_timeout", "config", "Tool Timeout (seconds)", Annotated[int, Limit(ge=5, le=3600)], _config("tool_timeout"), default=60),
    ),
    "approval": (
        _NAME,
        EditorField("ask", "general", "Question for the reviewer", LongText, ("description",)),
        EditorField(
            "expires_after_minutes", "config", "Expires after", Annotated[int, Limit(ge=1, le=MAX_MINUTES)] | None,
            _config(PERIOD_KEY), hint="null: never",
        ),
    ),
    "code": (
        _NAME, _ABOUT,
        EditorField("does", "config", "What should this step do?", LongText, _config("description_of_step")),
        EditorField("sample_input", "config", "Sample input (what the step before produces)", Sample, _config("sample_input")),
        EditorField("code", "config", "Step code", CodeText, _config("code")),
    ),
    "rule_decision": (
        _NAME, _ABOUT,
        EditorField(
            "rules", "config", "Rule", Annotated[list[Rule], Limit(min_length=1, max_length=20)],
            hint="all rules in their order, as in a new step",
        ),
        EditorField("otherwise", "config", "Otherwise →", Name, _config("otherwise_route"), hint="name of a step"),
    ),
    "model_decision": (
        _NAME, _ABOUT,
        EditorField("question", "config", "Question", LongText, _config("decision_instructions")),
        EditorField(
            "confidence_threshold", "config", "Confidence threshold", Annotated[float, Limit(ge=0, le=1)] | None,
            _config("decision_threshold"), hint="0 to 1, or null for that of the Settings",
        ),
        EditorField("when_unsure", "config", "Step for unsure answers", Name, _config("low_confidence_route"), hint="name of a step"),
    ),
    OTHER: (_NAME, _ABOUT),
    "start": (), "end": (), "trigger": (),
}
OF_A_LINKED = frozenset({"name", "description", "shared_agent", "instructions"})  # a step with a shared agent has no other field
STEP_FIELDS = frozenset({"otherwise", "when_unsure"})  # they hold the id of a step
TARGETS = STEP_FIELDS | {"rules"}  # what says where a Decision leads
_TOOL_LOOP = frozenset({"max_tool_rounds", "tool_timeout"})
HIDDEN_BY_MODE = {"deep_agent": _TOOL_LOOP, "debate": _TOOL_LOOP}  # as in executionModeFields.ts
_ADAPTERS: dict[tuple[str, str], TypeAdapter] = {
    (kind, own.key): TypeAdapter(own.takes) for kind, fields in FIELDS.items() for own in fields
}


def kind_of(node: dict[str, Any]) -> str:
    """What the planner calls this kind of node. Those that nobody can add any more are ``OTHER``."""
    config = node.get("config") or {}
    match node["node_type"]:
        case "agent" | "start" | "end" | "trigger" as kind:
            return kind
        case "human":
            return "approval"
        case "transformer" if config.get("transform_type") == "code":
            return "code"
        case "router" if (kind := config.get("router_type") or "rule") in ("rule", "decision"):
            return "rule_decision" if kind == "rule" else "model_decision"
    return OTHER


def field_of(kind: str, key: str) -> EditorField | None:
    return next((own for own in FIELDS[kind] if own.key == key), None)


def checked(kind: str, own: EditorField, value: Any) -> Any:
    """The value as this field takes it. ``ValueError`` when it does not, also as a ``ValidationError``."""
    value = _ADAPTERS[kind, own.key].validate_python(value)
    if own.choices and value not in own.choices:
        raise ValueError(f"'{value}' is none of {', '.join(own.choices)}")
    return value


# -- what a node holds --------------------------------------------------------------------------


def saved_at(node: dict[str, Any], path: tuple[str, ...]) -> Any:
    found: Any = node
    for part in path:
        found = found.get(part) if isinstance(found, dict) else None
    return found


def tool_name(entry: Any, known: Known) -> str:
    """The name of a tool in the ``skills`` of a node: its id, or for a new one its name."""
    tool = entry.get("tool") if isinstance(entry, dict) and isinstance(entry.get("tool"), dict) else entry
    if isinstance(tool, dict):
        return known.tools.get(str(tool.get("id") or "")) or str(tool.get("name") or GONE)
    return known.tools.get(str(tool), GONE)


def tools_in(node: dict[str, Any], known: Known) -> list[str]:
    entries = saved_at(node, _config("skills"))
    return list(dict.fromkeys(tool_name(entry, known) for entry in entries)) if isinstance(entries, list) else []


def artifacts_in(node: dict[str, Any], known: Known) -> list[Artifact]:
    """Without the deleted ones, which a run leaves out too."""
    ids, by_id = saved_at(node, _config("template_ids")), {str(artifact["id"]): artifact for artifact in known.artifacts}
    return [by_id[str(one)] for one in dict.fromkeys(ids) if str(one) in by_id] if isinstance(ids, list) else []


def tool_key(entry: Any) -> str:
    """By which the settings of a tool are saved in a step: its id, or in a new step its name."""
    tool = entry.get("tool") if isinstance(entry, dict) and isinstance(entry.get("tool"), dict) else entry
    return str(tool.get("id") or tool.get("name") or "") if isinstance(tool, dict) else str(tool)


def guards_in(node: dict[str, Any], known: Known) -> list[str]:
    """The tools whose actions wait for an approval, by the switch in the editor or by the own list of a deep agent."""
    listed = set(interrupts_of(node))
    apps = app_channels(node, known)
    return _where_all(node, known, lambda entry: (
        tool_key(entry) in switched_on(node) | listed or tool_name(entry, known) in listed or bool(apps.get(tool_name(entry, known)))
    ))


def interrupts_of(node: dict[str, Any]) -> list[str]:
    """Ids of tools and names of functions that wait for an approval only while the step is a deep agent."""
    if saved_at(node, _config("execution_mode")) != "deep_agent":
        return []
    entries = saved_at(node, _config("deep_agent_config", "interrupt_tools"))
    return [str(entry) for entry in entries] if isinstance(entries, list) else []


def switched_on(node: dict[str, Any]) -> set[str]:
    guards = saved_at(node, _config("skill_approval_configs"))
    return {key for key, own in guards.items() if isinstance(own, dict) and own.get("enabled")} if isinstance(guards, dict) else set()


IN_THE_CHAT = "chat"


def apps_of_step(node: dict[str, Any], known: Known) -> dict[str, tuple[str, CatalogueEntry]]:
    """The connected apps of a step by their names, each with the key of its settings.

    An older workflow can hold a whole tool with an address of its own under the name of an app. That one is no app.
    """
    entries, found = saved_at(node, _config("skills")), {}
    for entry in entries if isinstance(entries, list) else []:
        name, key = tool_name(entry, known), tool_key(entry)
        of_a_plan = isinstance(entry, dict) and entry.get("tool") == {"name": name, "source_tool": None}
        if (app := known.apps.get(name)) and (is_connected_app(key) or of_a_plan):
            found[name] = (key, app)
    return found


def app_channels(node: dict[str, Any], known: Known) -> dict[str, str]:
    """Where each connected app of a step asks before it changes something, by its name. Empty: a person has turned that off.

    An app asks in the chat until somebody chooses something else, as ``build_guard_lookup`` and guardOf.ts have it.
    Not in here: an app that only reads, as it never asks.
    """
    saved, channels = saved_at(node, _config("skill_approval_configs")), {}
    for name, (key, app) in apps_of_step(node, known).items():
        if not asks_first(app):
            continue
        own = saved.get(key) if isinstance(saved, dict) else None
        own = own if isinstance(own, dict) else {}
        channels[name] = (
            "" if own.get("enabled") is False else guard_channel(own.get("notification_channel")) if own.get("enabled") else IN_THE_CHAT
        )
    return channels


def _where_all(node: dict[str, Any], known: Known, asks: Callable[[Any], bool]) -> list[str]:
    """The names of tools. Where two tools have one name, only when both ask."""
    entries = saved_at(node, _config("skills"))
    quiet = {tool_name(entry, known) for entry in entries if not asks(entry)} if isinstance(entries, list) else set()
    return [name for name in tools_in(node, known) if name not in quiet]


def model_name(node: dict[str, Any], known: Known) -> str | None:
    """None when the step has the default model."""
    config = saved_at(node, _config("llm_config"))
    if not isinstance(config, dict):
        return None
    if name := known.models.get(str(config.get("config_id") or "")):
        return name
    model = config["llm"] if isinstance(config.get("llm"), dict) else config
    return "/".join(str(model[key]) for key in ("vendor_name", "name") if model.get(key)) or None


def makes_in(node: dict[str, Any], known: Known) -> dict[str, Any] | None:
    """The image or video model of a step. One that writes too makes images only where somebody chose it for that."""
    name, config = (model_name(node, known) or "").casefold(), saved_at(node, _config("llm_config"))
    for maker in known.makers:
        if maker.whole_name.casefold() == name and ("media_options" in config or not (maker.offers and maker.offers.writes_text)):
            options = config.get("media_options")
            options = {key: value for key, value in options.items() if key in _OPTIONS} if isinstance(options, dict) else {}
            return {"kind": maker.kind, "model": maker.whole_name, "options": options}
    return None


def read(node: dict[str, Any], own: EditorField, known: Known) -> Any:
    """What the field holds, with names in the place of ids."""
    match own.key:
        case "shared_agent":
            link = link_of(node["config"])
            return known.agents.get(str(link["agent_id"]), {"name": GONE})["name"] if link else None
        case "tools":
            return tools_in(node, known)
        case "tools_that_ask":
            apps = app_channels(node, known)
            return _where_all(node, known, lambda entry: tool_key(entry) in switched_on(node) or bool(apps.get(tool_name(entry, known))))
        case "makes":
            return makes_in(node, known)
        case "templates":
            return [artifact["name"] for artifact in artifacts_in(node, known)]
        case "logo_placement":
            placement = placement_in(node["config"])
            return placement if placement != placement_in({}) else None  # the editor begins with that one
        case "knowledge_store":
            store = saved_at(node, _config("rag_config", "rag_store_id"))
            return known.stores.get(str(store), GONE) if store else None
        case "rules":
            rules = saved_at(node, _config("conditions"))
            return [
                {"field": str(rule.get("field") or ""), "operator": str(rule.get("operator") or ""), "value": str(rule.get("value") or ""),
                 "next": known.steps.get(str(rule.get("target")), GONE)}
                for rule in (rules if isinstance(rules, list) else []) if isinstance(rule, dict)
            ]
    value = saved_at(node, own.path)
    if own.key in STEP_FIELDS:
        return known.steps.get(str(value), GONE) if value else None
    if value is None or value == "":
        return own.default
    return value if isinstance(value, (int, float)) else str(value)


def as_shown(own: EditorField, value: Any) -> str | None:
    """A value as a person finds it, or has to enter it, in the editor. None when the field is empty."""
    if value is None or value == "" or value == []:
        return None
    if own.choices:
        return own.choices.get(value, value)
    if own.key == "makes":
        chosen = (f"{_OPTIONS.get(name, name)}: {_shown(option)}" for name, option in value["options"].items())
        return ", ".join([value["model"], *chosen])
    if own.key == "logo_placement":
        return f"{value['position'].replace('_', ' ').capitalize()}, {value['size']}"
    if own.key == "expires_after_minutes":
        return f"{value} minutes"
    return ", ".join(value) if isinstance(value, list) else str(value)


def rule_as_shown(rule: dict[str, Any]) -> str:
    return f"If {rule['field'] or 'the whole text'} {_OPERATORS.get(rule['operator'], rule['operator'])} \"{rule['value']}\" → go to {rule['next']}"


def _shown(option: Any) -> str:
    return ("On" if option else "Off") if isinstance(option, bool) else str(option)


def sample_text(sample: Any) -> str:
    return json.dumps(sample, indent=2, ensure_ascii=False)


def fields_for_the_model() -> str:
    lines = []
    for kind, fields in FIELDS.items():
        said = []
        for own in fields:
            hint = own.hint or (" | ".join(own.choices) if own.choices else "")
            said.append(f"{own.key} ({hint})" if hint else own.key)
        if said:
            lines.append(f"- {kind}: {', '.join(said)}")
    return "\n".join(lines)
