"""What is wrong with a plan, in sentences that the model which wrote it can act on, and what is left for the user to do."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Iterable
from difflib import get_close_matches
from typing import Any

from pydantic import BaseModel

from app.features.agents.tool_catalogue import CatalogueEntry
from app.features.code_steps import CodeStepError, check_code, run_code
from app.features.exchange.import_service import check_bundle
from app.features.tools.loaders import google_maps
from app.features.tools.sandbox_tool import SandboxBusyError
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.features.workflow.workflow_compiler import check_workflow
from app.features.workflow_planner.builder import build_bundle, find_tool, outside_tools
from app.features.workflow_planner.plan import END, RESERVED, Agent, Approval, Code, ModelDecision, Plan, RuleDecision, Step, key_of
from app.graph.nodes.router_node import value_at
from app.utils.errors import SandboxNotRunningError, WorkflowBuilderError

MAX_SECONDS = 120  # for the code of all steps together
_MAX_ERROR = 500  # characters of what failing code says
_MAX_FIELDS = 20  # of a result that a problem names
# A step with one of these sends an address or a question to a service outside.
_ASK_OUTSIDE = frozenset({"crawl4ai", google_maps.SOURCE, "yahoo_finance_toolkit"})

Ways = dict[str, set[str]]  # the key of each step, and those of the steps after it


async def find_problems(plan: Plan, tools: list[CatalogueEntry]) -> list[str]:
    """Empty when the plan is a workflow that can be imported and run. Saves nothing, loads no tool, runs no code."""
    if problems := _names(plan):
        return problems  # nothing else can be said while it is not clear which steps there are
    if problems := [*_tools(plan, tools), *_flow(plan), *_what_comes_before(plan), *_code(plan)]:
        return problems
    return await _as_workflow(plan, tools)


async def try_code(plan: Plan) -> list[str]:
    """Run each code step on its sample, in the sandbox only.

    ``SandboxNotRunningError`` when that is off, ``SandboxBusyError`` when there is no room, and ``TimeoutError`` after
    ``MAX_SECONDS``: none says anything of the code. What was found before that counts.
    """
    problems: list[str] = []
    try:
        async with asyncio.timeout(MAX_SECONDS):
            for step in _of(plan, Code):
                result = await run_code(step.code, step.sample_input)
                if result.busy:
                    raise SandboxBusyError()
                if not result.ok:
                    problems.append(f"'{step.name}': the code fails on its sample_input: {result.error[:_MAX_ERROR]}")
                else:
                    problems += _fields_that_are_missing(plan, step, result.output)
    except (TimeoutError, SandboxBusyError, SandboxNotRunningError):
        if not problems:
            raise
    return problems


def _fields_that_are_missing(plan: Plan, step: Code, output: Any) -> list[str]:
    """When a rule_decision comes next and its rules could read nothing in this result."""
    decision = next((other for other in _of(plan, RuleDecision) if key_of(other.name) == key_of(step.next)), None)
    fields = list(dict.fromkeys(rule.field for rule in decision.rules if rule.field)) if decision else []
    if not fields or any(value_at(field, output) is not None for field in fields):
        return []
    given = [str(key)[:60] for key, value in output.items() if value is not None] if isinstance(output, dict) else []
    has = ", ".join(given[:_MAX_FIELDS])
    return [
        f"'{decision.name}' reads {', '.join(fields)}, but the result of '{step.name}' has {has or 'no fields'}. "
        "Let the code return what the rules read."
    ]


def notes_for_user(plan: Plan, tools: list[CatalogueEntry], *, has_decision_model: bool) -> list[str]:
    """What a person still has to do after the import."""
    notes = []
    for step in plan.steps:
        match step:
            case Code():
                notes.append(f"Open '{step.name}', press Test on sample, read the code, then Approve and save. The workflow does not start before that.")
            case Approval():
                notes.append(f"Choose a role in '{step.name}'. Without one, any Builder may answer.")
            case Agent():
                if step.needs_knowledge:
                    notes.append(f"Choose a knowledge store in the Knowledge tab of '{step.name}'. Without one it has no documents to answer from.")
                for name in outside_tools(step, tools):
                    notes.append(
                        f"Check the tool '{name}' in '{step.name}': it may act on real accounts. "
                        "The plan says that it only reads there, but nothing makes sure of that."
                        if step.only_reads else
                        f"Each action of the tool '{name}' in '{step.name}' waits for an approval that shows what it will do. "
                        "Choose a role there. Without one, any Builder may answer."
                    )
    notes += _ways_out(plan, tools)
    if (deciding := _of(plan, ModelDecision)) and not has_decision_model:
        notes.append(f"A decision model must be chosen in Settings. Without one, {_names_of(deciding)} always takes the way for unsure answers.")
    return notes


def _ways_out(plan: Plan, tools: list[CatalogueEntry]) -> list[str]:
    """A step also reads what the steps before it have said."""
    found = {key_of(step.name): [tool for said in step.tools for tool in find_tool(said, tools)] for step in _of(plan, Agent)}
    holds_data = {
        key_of(step.name) for step in _of(plan, Agent)
        if step.needs_knowledge or any(tool["category"] == "file_management" for tool in found[key_of(step.name)])
    }
    ways = _ways(plan)
    in_reach = holds_data.union(*(_after(key, ways) for key in holds_data))
    return [
        f"'{step.name}' has knowledge or files in reach and uses the tool '{tool['name']}': an address or a question can carry data "
        "out. Check that nothing confidential can get there."
        for step in _of(plan, Agent) if key_of(step.name) in in_reach
        for tool in found[key_of(step.name)] if tool["source_tool"] in _ASK_OUTSIDE
    ]


def claims(plan: Plan, tools: list[CatalogueEntry]) -> list[dict[str, Any]]:
    """The steps of which only the plan says that their tools change and send nothing. A person has to confirm each."""
    return [
        {"step": step.name, "tools": outside}
        for step in _of(plan, Agent) if step.only_reads and (outside := outside_tools(step, tools))
    ]


def _names(plan: Plan) -> list[str]:
    times = Counter(key_of(step.name) for step in plan.steps)
    problems = []
    for step in plan.steps:
        if key_of(step.name) in RESERVED:
            problems.append(f"'{step.name}' is a reserved name. Give the step another one.")
        elif times.pop(key_of(step.name), 1) > 1:
            problems.append(f"Several steps have the name '{step.name}'. Give each its own.")
        if set(step.name) & {"|", ":"}:  # LangGraph keeps them for itself, and its error names no step
            problems.append(f"'{step.name}': a name cannot have | or : in it. Give the step another one.")
    known = {key_of(step.name) for step in plan.steps} | {END}
    for step in plan.steps:
        named = dict.fromkeys(name for name, _ in step.ways())
        if isinstance(step, ModelDecision) and key_of(step.when_unsure) not in map(key_of, step.choices):
            problems.append(f"'{step.name}': when_unsure is '{step.when_unsure}', which is not one of its choices.")
        for name in named:
            if key_of(name) not in known:
                problems.append(f"'{step.name}' leads to '{name}', but there is no step with this name.")
            elif key_of(name) == key_of(step.name):
                problems.append(f"'{step.name}' leads to itself. Choose another next step.")
    return problems


def _tools(plan: Plan, tools: list[CatalogueEntry]) -> list[str]:
    problems = []
    for step in _of(plan, Agent):
        for said in step.tools:
            found = find_tool(said, tools)
            if len(found) > 1:
                problems.append(f"'{step.name}': several tools here have the name '{said}', so it cannot be used. Ask the user to rename one.")
            elif not found:
                near = get_close_matches(said.casefold(), names := {tool["name"].casefold(): tool["name"] for tool in tools}, cutoff=0.4)
                closest = f" The closest are: {', '.join(names[name] for name in near)}." if near else ""
                problems.append(f"'{step.name}': the tool '{said}' is missing here.{closest} Use one that is here, or none.")
    return problems


def _flow(plan: Plan) -> list[str]:
    ways, problems = _ways(plan), []
    entry = plan.steps[0]
    reached = {key_of(entry.name)} | _after(key_of(entry.name), ways)
    for step in plan.steps:
        if key_of(step.name) not in reached:
            problems.append(f"No way leads to '{step.name}'. Lead a step to it, or leave it out.")
        elif END not in _after(key_of(step.name), ways):
            problems.append(f"No way leads from '{step.name}' to End.")

    alone = {**ways, **{key_of(step.name): set() for step in _of(plan, Approval)}}
    if round_and_round := [step for step in plan.steps if key_of(step.name) in _after(key_of(step.name), alone)]:
        problems.append(f"{_names_of(round_and_round)} can go round without a person. Put an approval into the loop, or take the way back out.")

    by_key = {key_of(step.name): step for step in plan.steps}
    for step in _of(plan, Approval):
        key, then = key_of(step.name), key_of(step.rejected)
        if key not in _after(then, ways):
            continue
        decision = by_key[then]
        unsure = key_of(decision.when_unsure) if isinstance(decision, ModelDecision) else then
        if key == unsure or key in _after(unsure, ways):
            problems.append(
                f"After a rejection '{step.name}' comes round again without a reason. Let rejected lead to a model_decision that asks "
                "whether the comment says what to change, and whose when_unsure takes a way that ends the run."
            )
    return problems


def _what_comes_before(plan: Plan) -> list[str]:
    """Code and the fields of a rule need data. A Decision says nothing itself, so what was said before it counts."""
    by_key = {key_of(step.name): step for step in plan.steps}
    before: dict[str, list[Step]] = {}
    for step in plan.steps:
        for name, _ in step.ways():
            before.setdefault(key_of(name), []).append(step)
    problems = []
    for step in plan.steps:
        if isinstance(step, Code):
            wants = "calculates with data"
        elif isinstance(step, RuleDecision) and (field := next((rule.field for rule in step.rules if rule.field), "")):
            wants = f"reads the field '{field}'"
        else:
            continue
        speakers, looked, todo = [], set(), [step]
        while todo:
            if (key := key_of(todo.pop().name)) in looked:
                continue
            looked.add(key)
            if key == key_of(plan.steps[0].name):
                speakers.append("the message of the user")
            for giver in before.get(key, []):
                if isinstance(giver, (RuleDecision, ModelDecision)):
                    todo.append(giver)
                elif isinstance(giver, Approval):
                    if key_of(giver.rejected) == key:  # where approved leads is checked below
                        speakers.append(f"'{giver.name}'")
                elif not (isinstance(giver, Code) or giver.output == "json"):
                    speakers.append(f"'{giver.name}'")
        for speaker in dict.fromkeys(speakers):
            problems.append(
                f"'{step.name}' {wants}, but {speaker} before it gives text without fields. "
                "Put an agent with output json between them."
            )
    for step in _of(plan, Approval):
        if isinstance(by_key.get(key_of(step.approved)), (Code, RuleDecision, ModelDecision)):
            problems.append(
                f"'{step.name}': approved leads to '{step.approved}', which would get only the word approved. "
                "Decide and calculate before the approval, and lead approved to an agent."
            )
        if key_of(step.rejected) == END:
            problems.append(
                f"'{step.name}': rejected leads to End, so nobody says it. Lead rejected to an agent that says what was rejected and why."
            )
    return problems


def _code(plan: Plan) -> list[str]:
    problems = []
    for step in _of(plan, Code):
        try:
            check_code(step.code)
        except CodeStepError as exc:
            problems.append(f"'{step.name}': {exc.message}")
    return problems


async def _as_workflow(plan: Plan, tools: list[CatalogueEntry]) -> list[str]:
    """What the import and the engine themselves refuse."""
    bundle = build_bundle(plan, tools)
    try:
        await check_bundle(bundle)
        await check_workflow(bundle["workflows"][0])
    except (WorkflowBuilderError, ValueError) as exc:  # LangGraph refuses a graph with a ValueError
        return [str(exc)]
    return []


def _ways(plan: Plan) -> Ways:
    return {key_of(step.name): {key_of(name) for name, _ in step.ways()} for step in plan.steps}


def _after(key: str, ways: Ways) -> set[str]:
    """All steps that can come after this one. It is one of them itself when a way leads back."""
    found: set[str] = set()
    todo = [key]
    while todo:
        new = ways.get(todo.pop(), set()) - found
        found |= new
        todo += new
    return found


def _of[Kind: BaseModel](plan: Plan, kind: type[Kind]) -> list[Kind]:
    return [step for step in plan.steps if isinstance(step, kind)]


def _names_of(steps: Iterable[Step]) -> str:
    return " and ".join(f"'{step.name}'" for step in steps)
