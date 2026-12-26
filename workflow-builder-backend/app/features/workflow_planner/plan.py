"""The plan of a workflow, as a model writes it: what each step does, and which one comes next.

It has no ids, addresses, keys, roles or settings: ``builder`` adds what a workflow needs, and nothing that a plan says can
set them. A field that does not exist is refused and not ignored. Otherwise a model that misspells one, or asks for a
setting that a plan cannot give, would take it for done.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, ValidationError, model_validator,
)
from pydantic_core import to_json

from app.features.approvals.approval_expiry import MAX_MINUTES
from app.features.code_steps import MAX_SAMPLE, json_in
from app.features.templates.placement import LogoPlacement
from app.features.workflow.arrows import APPROVED, REJECTED
from app.graph.nodes.node_utils import normalize_node_name
from app.utils.errors import WorkflowBuilderError

MAX_STEPS = 30
MAX_TEXT = 20_000  # characters of one text of a saved workflow that a model reads, and so also writes
_MAX_PROBLEMS = 20
_WORDS = {
    "model_attributes_type": "is not an object", "missing": "is missing", "extra_forbidden": "does not exist: leave it out",
    "union_tag_not_found": "has no kind", "union_tag_invalid": "has a kind that does not exist",
}

# Tags are never visible, and the others turn the order of what a person reads. Joiners are part of emojis and of many scripts.
_HIDDEN = re.compile(r"[\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]")

Way = tuple[str, str | None]  # the name of the next step, and the condition of the arrow to it
Ways = dict[str, set[str]]  # the key of each step, and those of the steps after it


def key_of(name: str) -> str:
    """What the engine calls a step. Two names with the same key are one step for it."""
    return normalize_node_name(name)


END = key_of("End")
RESERVED = {key_of(name) for name in ("End", "Start", "Chat Trigger")}


def _storable(text: str) -> str:
    if "\x00" in text:  # Postgres stores no NUL
        raise ValueError("has a character that cannot be stored")
    if _HIDDEN.search(text):
        raise ValueError("has invisible characters, or some that turn the order of the text. Leave them out")
    return text


def _small(data: Any) -> Any:
    try:
        text = to_json(data)
    except ValueError:
        raise ValueError("is nested too deeply, or has characters that cannot be stored") from None
    if len(text) > MAX_SAMPLE or b"\\u0000" in text:
        raise ValueError(f"is longer than {MAX_SAMPLE} characters, or has characters that cannot be stored")
    _storable(text.decode())
    return data


def _data(value: Any) -> Any:
    """Models often write JSON as a text."""
    data = json_in(value, strict=False) if isinstance(value, str) else value
    if not isinstance(data, (dict, list)):
        raise ValueError("is not a JSON object or list")
    return data


def _as_text(value: Any) -> Any:
    return json.dumps(value) if isinstance(value, (bool, int, float)) else value


def _text(most: int, least: int = 1) -> Any:
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=least, max_length=most), AfterValidator(_storable)]


Name = Annotated[_text(60), AfterValidator(lambda name: " ".join(name.split()))]
ToolName = _text(255)
Sentence = _text(400)
Text = _text(4_000)
OrEmpty = _text(4_000, least=0)
LongText = CodeText = _text(MAX_TEXT)
LongOrEmpty = _text(MAX_TEXT, least=0)
Sample = Annotated[dict[str, Any] | list[Any], BeforeValidator(_data), AfterValidator(_small)]


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Step(Part):
    name: Name
    why: Sentence = Field(description="One sentence for the user. A model_decision reads that of its choices, or the ask of an approval")


class Makes(Part):
    """An image or a video, made by a model of the list of models"""

    kind: Literal["image", "video"]
    model: ToolName = Field(description="Exact name from the list of models")
    options: Annotated[dict[_text(40), bool | int | _text(40)], Field(max_length=10)] = Field(
        {}, description="Only what must differ from the default",
    )


class Logo(LogoPlacement):
    """A corner of the finished image"""


class Agent(_Step):
    """A model that reads, writes or uses tools, or that makes an image or a video"""

    kind: Literal["agent"]
    role: Text
    task: Text
    constraints: OrEmpty = ""
    structure: OrEmpty = Field("", description="Form of the answer. For json: its fields and types")
    output: Literal["markdown", "json"] = "markdown"
    tools: list[ToolName] = Field([], max_length=10, description="Exact names from the list of tools")
    needs_knowledge: bool = Field(False, description="Answers from documents that the user adds later")
    only_reads: bool = Field(False, description="True only if its tools change and send nothing")
    makes: Makes | None = Field(None, description="Only for a step that makes an image or a video. Its task says how")
    templates: list[ToolName] = Field([], max_length=10, description="Exact names of artifacts")
    logo: Logo | None = Field(None, description="Only with makes image and a logo in templates")
    next: Name

    def ways(self) -> list[Way]:
        return [(self.next, None)]


class SharedAgent(_Step):
    """An agent of the list of agents, as it is. It keeps its own role, task, tools and settings"""

    kind: Literal["shared_agent"]
    agent: ToolName = Field(description="Exact name from the list of agents")
    instructions: OrEmpty = Field("", description="Only what this step needs beside what the agent does anyway")
    next: Name

    def ways(self) -> list[Way]:
        return [(self.next, None)]


class Shared(Agent):
    """A ``SharedAgent`` with what the agent does: never in a plan, only for what judges and builds one."""

    agent: str
    own: dict[str, Any]  # what is saved for the step
    of_agent: dict[str, Any]  # the config of the agent, which leaves the server with no plan and no file
    free: list[str]  # its tools that wait for no approval


class Code(_Step):
    """A fixed calculation: exact numbers and rules. No network, no files. Only after an agent with output json or another code"""

    kind: Literal["code"]
    does: Sentence
    code: CodeText = Field(description="Python with def run(input). Returns an object. ValueError when input is wrong")
    sample_input: Sample = Field(description="Realistic input, as the step before gives it")
    next: Name

    def ways(self) -> list[Way]:
        return [(self.next, None)]


class Rule(Part):
    field: _text(200, least=0) = Field("", description="Field in the JSON of the step before, a.b for a nested one. Empty: its text")
    operator: Literal["equals", "contains", "greater_than", "less_than"]
    value: Annotated[_text(400), BeforeValidator(_as_text)]
    next: Name


class RuleDecision(_Step):
    """The first rule that fits chooses the next step"""

    kind: Literal["rule_decision"]
    rules: list[Rule] = Field(min_length=1, max_length=20)
    otherwise: Name

    def ways(self) -> list[Way]:
        return [*((rule.next, None) for rule in self.rules), (self.otherwise, None)]


class ModelDecision(_Step):
    """A model reads the text of the step before and chooses"""

    kind: Literal["model_decision"]
    question: Text
    choices: list[Name] = Field(min_length=2, max_length=10, description="Next steps")
    when_unsure: Name = Field(description="One of choices, the safest")

    def ways(self) -> list[Way]:
        return [(choice, None) for choice in self.choices]


class Approval(_Step):
    """A person approves or rejects what the step before made"""

    kind: Literal["approval"]
    ask: Text = Field(description="What the reviewer decides, and what happens after each answer")
    approved: Name = Field(description="Next step, an agent or End")
    rejected: Name = Field(description="Next step, never End. The comment of the reviewer is its input")
    expires_after_minutes: int | None = Field(None, ge=1, le=MAX_MINUTES, description="Then it counts as rejected")

    def ways(self) -> list[Way]:
        return [(self.approved, APPROVED), (self.rejected, REJECTED)]


Step = Annotated[Agent | SharedAgent | Code | RuleDecision | ModelDecision | Approval, Field(discriminator="kind")]


class Plan(Part):
    """A workflow. The first step gets the message of the user and its files. Steps name the next step; End ends the run"""

    name: Name
    description: Sentence
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS)

    @model_validator(mode="before")
    @classmethod
    def _not_too_many(cls, data: Any) -> Any:
        """Before any step is read."""
        if isinstance(data, dict) and isinstance(steps := data.get("steps"), list) and len(steps) > MAX_STEPS:
            raise ValueError(f"The plan has {len(steps)} steps, and at most {MAX_STEPS} are possible")
        return data


class PlanRefusedError(WorkflowBuilderError):
    """This is no plan. ``problems`` are sentences that the model which wrote it can act on."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(" ".join(problems), status_code=422)


# -- the names, and the way through the steps ----------------------------------------------------


def name_problem(name: str) -> str:
    if key_of(name) in RESERVED:
        return f"'{name}' is a reserved name. Give the step another one."
    if set(name) & {"|", ":"}:  # LangGraph keeps them for itself, and its error names no step
        return f"'{name}': a name cannot have | or : in it. Give the step another one."
    return ""


def way_problems(step: Step, known: Collection[str]) -> list[str]:
    """``known`` are the keys of all steps, with the End."""
    problems = []
    if isinstance(step, ModelDecision) and key_of(step.when_unsure) not in map(key_of, step.choices):
        problems.append(f"'{step.name}': when_unsure is '{step.when_unsure}', which is not one of its choices.")
    for name in dict.fromkeys(name for name, _ in step.ways()):
        if key_of(name) not in known:
            problems.append(f"'{step.name}' leads to '{name}', but there is no step with this name.")
        elif key_of(name) == key_of(step.name):
            problems.append(f"'{step.name}' leads to itself. Choose another next step.")
    return problems


def ways_of(plan: Plan) -> Ways:
    return {key_of(step.name): {key_of(name) for name, _ in step.ways()} for step in plan.steps}


def after(key: str, ways: Ways) -> set[str]:
    """All steps that can come after this one. It is one of them itself when a way leads back."""
    found: set[str] = set()
    todo = [key]
    while todo:
        new = ways.get(todo.pop(), set()) - found
        found |= new
        todo += new
    return found


def check_plan(data: Any) -> Plan:
    """The plan in what a model wrote, which ``MAX_ANSWER`` has bounded already."""
    if not isinstance(data, dict):
        raise PlanRefusedError(["The answer has no plan: write one JSON object and nothing else."])
    try:
        return Plan.model_validate(data)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_input=False, include_context=False)
        raise PlanRefusedError([_sentence(error, data) for error in errors[:_MAX_PROBLEMS]]) from None


def why_of(error: dict[str, Any]) -> str:
    """What is wrong with a field, to be written right after its name."""
    if error["type"] == "value_error":
        return f" {error['msg'].removeprefix('Value error, ')}"
    return f" {why}" if (why := _WORDS.get(error["type"])) else f": {error['msg']}"


def place_of(where: list[int | str]) -> str:
    return ".".join(str(part + 1 if isinstance(part, int) else part)[:60] for part in where)


def _sentence(error: dict[str, Any], data: dict[str, Any]) -> str:
    where, why = list(error["loc"]), why_of(error)
    if not where:
        return f"{why.removeprefix(': ').strip()}."
    step = ""
    if where[0] == "steps" and len(where) > 1:
        said = data["steps"][where[1]]
        name = said.get("name") if isinstance(said, dict) else None
        step = f"'{name[:60]}'" if isinstance(name, str) else f"Step {where[1] + 1}"
        where = where[3:]  # without the kind of the step
    return f"{': '.join(filter(None, (step, place_of(where))))}{why}."
