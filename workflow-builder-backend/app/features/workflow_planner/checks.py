"""What is wrong with a plan, in sentences that the model which wrote it can act on, and what is left for the user to do."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from difflib import get_close_matches
from typing import Any

from pydantic import BaseModel

from app.features.agents.tool_catalogue import CatalogueEntry
from app.features.code_steps import CodeStepError, check_code, run_code
from app.features.exchange.import_service import check_bundle
from app.features.templates.catalogue import IMAGE, LOGO, Artifact, find_artifact
from app.features.templates.catalogue import name_problem as artifact_problem
from app.features.tools.loaders import google_maps
from app.features.tools.sandbox_tool import SandboxBusyError
from app.features.workflow.workflow_compiler import check_workflow
from app.features.workflow_planner.builder import apps_in, build_bundle, find_tool, last_speakers, outside_tools, unknown_tools
from app.features.workflow_planner.media import Maker, all_options, find_maker, maker_of, price_of, read_options
from app.features.workflow_planner.plan import (
    END, Agent, Approval, Code, Makes, ModelDecision, Plan, RuleDecision, Shared, Step, Ways, after, key_of, name_problem, way_problems, ways_of,
)
from app.graph.nodes.router_node import value_at
from app.models.agent_link import link_of, with_agent
from app.models.template import is_document
from app.utils.errors import SandboxNotRunningError, WorkflowBuilderError

MAX_SECONDS = 120  # for the code of all steps together
_MAX_ERROR = 500  # characters of what failing code says
_MAX_FIELDS = 20  # of a result that a problem names
# A step with one of these sends an address or a question to a service outside.
_ASK_OUTSIDE = frozenset({"crawl4ai", google_maps.SOURCE, "yahoo_finance_toolkit"})


async def find_problems(
    plan: Plan, tools: list[CatalogueEntry], makers: Sequence[Maker] = (), artifacts: Sequence[Artifact] = (),
) -> list[str]:
    """Empty when the plan is a workflow that can be imported and run. Saves nothing, loads no tool, runs no code."""
    if problems := _names(plan):
        return problems  # nothing else can be said while it is not clear which steps there are
    if problems := [*tool_problems(plan, tools), *artifact_problems(plan, artifacts), *step_problems(plan, makers, artifacts)]:
        return problems
    return await _as_workflow(plan, tools, makers, artifacts)


def step_problems(plan: Plan, makers: Sequence[Maker], artifacts: Sequence[Artifact] = ()) -> list[str]:
    """What is wrong with the way through these steps, and with those that calculate or make images and videos."""
    return [*_media(plan, makers), *_use_of_artifacts(plan, makers, artifacts), *_flow(plan), *_what_comes_before(plan), *code_problems(plan)]


async def try_code(plan: Plan, only: set[str] | None = None) -> list[str]:
    """Run each code step on its sample, in the sandbox only. ``only`` those with these names, when it is given.

    ``SandboxNotRunningError`` when that is off, ``SandboxBusyError`` when there is no room, and ``TimeoutError`` after
    ``MAX_SECONDS``: none says anything of the code. What was found before that counts.
    """
    problems: list[str] = []
    try:
        async with asyncio.timeout(MAX_SECONDS):
            for step in _of(plan, Code):
                if only is not None and step.name not in only:
                    continue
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


def notes_for_user(
    plan: Plan, tools: list[CatalogueEntry], *, has_decision_model: bool, quiet: Collection[tuple[str, str]] = (),
) -> list[str]:
    """What a person still has to do after the import. ``quiet`` are steps, each with a tool that does not ask there."""
    notes = []
    for step in plan.steps:
        match step:
            case Code():
                notes.append(f"Open '{step.name}', press Test on sample, read the code, then Approve and save. The workflow does not start before that.")
            case Approval():
                notes.append(f"Choose a role in '{step.name}'. Without one, any Builder may answer.")
            case Shared():
                notes.append(
                    f"'{step.name}' shares the agent '{step.agent}'. Whoever changes the agent changes this step too. "
                    "To avoid that, open the step and choose a version."
                )
            case Agent():
                if step.needs_knowledge:
                    notes.append(f"Choose a knowledge store in the Knowledge tab of '{step.name}'. Without one it has no documents to answer from.")
                for name in outside_tools(step, tools):
                    is_app = bool(apps_in([name], tools))
                    if (step.name, name) in quiet and (is_app or not step.only_reads):
                        continue
                    notes.append(_on_an_app(step, name) if is_app else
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


def _on_an_app(step: Agent, name: str) -> str:
    if step.only_reads:
        return (
            f"'{step.name}' should only read with '{name}'. Whatever would change something there asks a person first anyway. "
            "In a schedule nobody is in the chat, so there it is refused."
        )
    return (
        f"'{name}' reads freely in '{step.name}'. What changes something waits for an approval that shows what it will do. Choose a role "
        "there. Without one, any Builder may answer, and sees the content, for example a draft from somebody's own mailbox."
    )


def connect_first(names: Iterable[str]) -> list[str]:
    """What people do before a workflow can use these connected apps. Said once, for all of them."""
    if not (apps := " and ".join(f"'{name}'" for name in names)):
        return []
    return [
        f"Everybody who uses this workflow first connects their own account of {apps}, in the chat app under Settings > Connected accounts. "
        "A schedule uses the account of whoever last saved the schedule, and a shared bot has none."
    ]


def apps_of(plan: Plan, tools: list[CatalogueEntry]) -> list[str]:
    return [app["name"] for app in apps_in((said for step in _of(plan, Agent) for said in step.tools), tools)]


def _ways_out(plan: Plan, tools: list[CatalogueEntry]) -> list[str]:
    """A step also reads what the steps before it have said."""
    found = {key_of(step.name): [tool for said in step.tools for tool in find_tool(said, tools)] for step in _of(plan, Agent)}
    holds_data = {
        key_of(step.name) for step in _of(plan, Agent)
        if step.needs_knowledge or any(tool["category"] == "file_management" for tool in found[key_of(step.name)])
    }
    ways = ways_of(plan)
    in_reach = holds_data.union(*(after(key, ways) for key in holds_data))
    return [
        f"'{step.name}' has knowledge or files in reach and uses the tool '{tool['name']}': an address or a question can carry data "
        "out. Check that nothing confidential can get there."
        for step in _of(plan, Agent) if key_of(step.name) in in_reach
        for tool in found[key_of(step.name)] if tool["source_tool"] in _ASK_OUTSIDE
    ]


def claims(plan: Plan, tools: list[CatalogueEntry]) -> list[dict[str, Any]]:
    """What a person has to confirm: that tools change and send nothing, as only the plan says, and what is paid without asking."""
    free = without_approval(plan)
    return [
        {"step": step.name, "tools": outside}
        for step in _of(plan, Agent) if step.only_reads and (outside := unknown_tools(step, tools))
    ] + [
        {"step": step.name, "tools": outside, "text": (
            f"'{step.name}' shares the agent '{step.agent}', which may act with {' and '.join(outside)} without an approval."
        )}
        for step in _of(plan, Shared) if (outside := outside_tools(Agent.model_construct(tools=step.free), tools))
    ] + [
        {"step": step.name, "tools": [], "text": paid_without_approval(step)}
        for step in _of(plan, Agent) if step.makes and key_of(step.name) in free
    ]


def paid_without_approval(step: Agent) -> str:
    """Also a schedule or a message in Telegram may start the workflow."""
    return f"'{step.name}' makes {_a(step.makes.kind)}, which is paid, without an approval before it."


def _names(plan: Plan) -> list[str]:
    times = Counter(key_of(step.name) for step in plan.steps)
    problems = []
    for step in plan.steps:
        if problem := name_problem(step.name):
            problems.append(problem)
        if times.pop(key_of(step.name), 1) > 1:
            problems.append(f"Several steps have the name '{step.name}'. Give each its own.")
    known = {key_of(step.name) for step in plan.steps} | {END}
    return problems + [problem for step in plan.steps for problem in way_problems(step, known)]


def tool_problems(plan: Plan, tools: list[CatalogueEntry]) -> list[str]:
    problems = []
    for step in _written(plan):
        for said in step.tools:
            found = find_tool(said, tools)
            if len(found) > 1:
                problems.append(f"'{step.name}': several tools here have the name '{said}', so it cannot be used. Ask the user to rename one.")
            elif not found:
                near = get_close_matches(said.casefold(), names := {tool["name"].casefold(): tool["name"] for tool in tools}, cutoff=0.4)
                closest = f" The closest are: {', '.join(names[name] for name in near)}." if near else ""
                problems.append(f"'{step.name}': the tool '{said}' is missing here.{closest} Use one that is here, or none.")
    return problems


def artifact_problems(plan: Plan, artifacts: Sequence[Artifact]) -> list[str]:
    """Names that are none here, and a place for a logo that is not there."""
    problems = [
        f"'{step.name}': {problem}" for step in _written(plan) for said in step.templates if (problem := artifact_problem(said, artifacts))
    ]
    return problems or [
        f"'{step.name}' has a place for a logo, but {'no logo in templates' if makes_image else 'makes no image'}. "
        "The app puts a logo of the templates only on images. Leave logo out, or put the name of the logo into templates."
        for step in _written(plan) if step.logo and not (
            (makes_image := bool(step.makes and step.makes.kind == "image")) and _kinds(step, artifacts)[LOGO]
        )
    ]


def _kinds(step: Agent, artifacts: Sequence[Artifact]) -> Counter[str]:
    ids = {artifact["id"]: artifact["category"] for said in step.templates for artifact in find_artifact(said, artifacts)[:1]}
    return Counter(ids.values())


def _use_of_artifacts(plan: Plan, makers: Sequence[Maker], artifacts: Sequence[Artifact]) -> list[str]:
    """What a step cannot do with the artifacts that it has."""
    problems = []
    for step in _written(plan):
        has = _kinds(step, artifacts)
        if has[LOGO] > 1:
            problems.append(f"'{step.name}' has {has[LOGO]} logos, and a step can have only one.")
        if not step.makes:
            continue
        if step.makes.kind == "video" and has[LOGO]:
            problems.append(f"'{step.name}' makes a video, and the app puts no logo on videos. Leave the logo out, and say so.")
        if documents := sum(number for category, number in has.items() if is_document(category)):
            problems.append(f"'{step.name}' makes {_a(step.makes.kind)}, so it cannot read documents, and has {documents} in templates. Give them to an agent.")
        maker = next((maker for maker in find_maker(step.makes.model, makers) if maker.kind == step.makes.kind), None)
        if maker and maker.offers and has[IMAGE] > (most := maker.offers.takes.most if maker.offers.takes else 0):
            problems.append(f"'{step.name}' has {has[IMAGE]} images in templates, and its model takes {f'at most {most}' if most else 'none'}.")
    return problems


def _media(plan: Plan, makers: Sequence[Maker]) -> list[str]:
    by_key, problems = {key_of(step.name): step for step in plan.steps}, []
    for step in _of(plan, Agent):
        if not (makes := step.makes):
            continue
        problems += model_problems(step.name, makes, makers)
        for has, what in () if isinstance(step, Shared) else ((step.tools, "use tools"), (step.output == "json", "answer with json"), (step.needs_knowledge, "read documents")):
            if has:
                problems.append(f"'{step.name}' makes {_a(makes.kind)}, so it cannot {what}. Let an agent of its own do that, and write the brief.")
        if isinstance(then := by_key.get(key_of(step.next)), (Code, RuleDecision, ModelDecision)):
            problems.append(
                f"'{step.name}' gives only {_a(makes.kind)}, which '{then.name}' after it cannot read. "
                "Calculate and decide before it, and lead it to an approval, an agent or End."
            )
    ways, last = ways_of(plan), last_speakers(plan)
    for step in _of(plan, Agent):
        if step.makes:
            behind = after(key_of(step.name), ways)
            problems += [
                _not_shown(step, end) for end in last if end is not step and key_of(end.name) in behind and _shows_no_links(end)
                and not (isinstance(end, Code) and key_of(step.next) == key_of(end.name))  # said above
            ]
    free = without_approval(plan) | _after_a_rejection(plan)
    return problems + [
        f"'{step.name}' makes a video, which costs most, and a way leads to it without an approval, or without a new one after a rejection. "
        "Put an approval of the brief right before it, on every way."
        for step in _of(plan, Agent) if step.makes and step.makes.kind == "video" and key_of(step.name) in free
    ]


def _shows_no_links(step: Agent | Code) -> bool:
    return isinstance(step, Code) or bool(step.makes) or step.output == "json"


def _not_shown(made: Agent, end: Agent | Code) -> str:
    what = "a result" if isinstance(end, Code) else f"only {_a(end.makes.kind)} of its own" if end.makes else "json"
    return (
        f"'{end.name}' can give the last answer of a run, and that is {what}. So nobody sees {_a(made.makes.kind)} of '{made.name}'. "
        f"Lead '{end.name}' to an agent that answers with markdown, ends the run and shows all that was made."
    )


def reached(plan: Plan, refused: Collection[str] = ()) -> set[str]:
    """The keys of the steps that a run can reach when nobody approves in the approvals with these keys."""
    ways, first = _when_refused(plan, refused), key_of(plan.steps[0].name)
    return {first} | after(first, ways)


def without_approval(plan: Plan) -> set[str]:
    """The keys of the steps that a run can reach although nobody has approved anything: whoever rejects has not."""
    return reached(plan, _keys_of_approvals(plan))


def _when_refused(plan: Plan, refused: Collection[str]) -> Ways:
    return ways_of(plan) | {key_of(step.name): {key_of(step.rejected)} for step in _of(plan, Approval) if key_of(step.name) in refused}


def _keys_of_approvals(plan: Plan) -> set[str]:
    return {key_of(step.name) for step in _of(plan, Approval)}


def _after_a_rejection(plan: Plan) -> set[str]:
    """What a run can reach from each rejection before somebody approves again."""
    ways, here = _when_refused(plan, _keys_of_approvals(plan)), reached(plan)
    rejected = {key_of(step.rejected) for step in _of(plan, Approval) if key_of(step.name) in here}
    return rejected.union(*(after(key, ways) for key in rejected))


def model_problems(name: str, makes: Makes, makers: Sequence[Maker]) -> list[str]:
    """What is wrong with the model and the options of the step with this name."""
    said, kind, found = makes.model, makes.kind, find_maker(makes.model, makers)
    fitting = [maker for maker in found if maker.kind == kind]
    if len(fitting) > 1:
        return [f"'{name}': several models here have the name '{said}'. Write one of: {', '.join(m.whole_name for m in fitting)}."]
    if fitting:
        return [f"'{name}': {problem}" for problem in read_options(fitting[0], makes.options)[1]]
    wrong = f"makes no {kind}" if found else "is missing here"
    here = ", ".join(maker.whole_name for maker in makers if maker.kind == kind)
    repair = f"Use one of: {here}." if here else (
        f"There is no model for {_a(kind)} here. Leave the step out, say that one can be added in LLM Hub, and propose what is possible."
    )
    return [f"'{name}': the model '{said}' {wrong}. {repair}"]


def _a(kind: str) -> str:
    return "an image" if kind == "image" else "a video"


async def models_of(plan: Plan, makers: Sequence[Maker]) -> list[dict[str, Any]]:
    """The models that make images and videos in this plan, with all options and the price, null when nobody knows it."""
    made = []
    for step in _of(plan, Agent):
        if step.makes:
            maker = maker_of(step.makes, makers)
            options = all_options(maker, read_options(maker, step.makes.options)[0])
            made.append({
                "step": step.name, "kind": maker.kind, "model": maker.name, "options": options, "price": await price_of(maker, options),
            })
    return made


def go_by_images(plan: Plan, artifacts: Sequence[Artifact]) -> set[str]:
    """The names of the steps that give images of the templates to their model."""
    return {step.name for step in _of(plan, Agent) if step.makes and _kinds(step, artifacts)[IMAGE]}


def notes_on_costs(models: list[dict[str, Any]], with_images: Collection[str] = ()) -> list[str]:
    plus = ", plus what the provider asks for the images it goes by"
    return [
        f"Each run of '{made['step']}' is paid: " + (
            f"{made['price'][0].lower()}{made['price'][1:]} with the model {made['model']}{plus if made['step'] in with_images else ''}." if made["price"] else
            f"what {_a(made['kind'])} of the model {made['model']} costs is not known here. Look at its provider before you use it often."
        ) for made in models
    ]


def _flow(plan: Plan) -> list[str]:
    ways, problems = ways_of(plan), []
    here = reached(plan)
    for step in plan.steps:
        if key_of(step.name) not in here:
            problems.append(f"No way leads to '{step.name}'. Lead a step to it, or leave it out.")
        elif END not in after(key_of(step.name), ways):
            problems.append(f"No way leads from '{step.name}' to End.")

    problems += [loop_problem(plan, loop) for loop in loops(plan)]

    by_key = {key_of(step.name): step for step in plan.steps}
    for step in _of(plan, Approval):
        key, then = key_of(step.name), key_of(step.rejected)
        if key not in after(then, ways):
            continue
        decision = by_key[then]
        unsure = key_of(decision.when_unsure) if isinstance(decision, ModelDecision) else then
        if key == unsure or key in after(unsure, ways):
            problems.append(
                f"After a rejection '{step.name}' comes round again without a reason. Let rejected lead to a model_decision that asks "
                "whether the comment says what to change, and whose when_unsure takes a way that ends the run."
            )
    return problems


def loops(plan: Plan) -> list[set[str]]:
    """The keys of the steps that can go round without a person, those of each loop together."""
    alone = {**ways_of(plan), **{key: set() for key in _keys_of_approvals(plan)}}
    behind = {key_of(step.name): after(key_of(step.name), alone) for step in plan.steps}
    found: list[set[str]] = []
    for key, then in behind.items():
        if key in then and not any(key in loop for loop in found):
            found.append({other for other in then if key in behind.get(other, ())})
    return found


def loop_problem(plan: Plan, loop: set[str]) -> str:
    names = _names_of(step for step in plan.steps if key_of(step.name) in loop)
    return f"{names} can go round without a person. Put an approval into the loop, or take the way back out."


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
                elif not (isinstance(giver, Code) or giver.output in ("json", None) or giver.makes):  # ``_media`` tells of the last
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


def code_problems(plan: Plan) -> list[str]:
    problems = []
    for step in _of(plan, Code):
        try:
            check_code(step.code)
        except CodeStepError as exc:
            problems.append(f"'{step.name}': {exc.message}")
    return problems


async def _as_workflow(
    plan: Plan, tools: list[CatalogueEntry], makers: Sequence[Maker], artifacts: Sequence[Artifact],
) -> list[str]:
    """What the import and the engine themselves refuse."""
    bundle = build_bundle(plan, tools, makers, artifacts)
    try:
        await check_bundle(bundle)
        of_agents = {key_of(step.name): step.of_agent for step in _of(plan, Shared)}
        for node in bundle["workflows"][0]["nodes"]:
            if link_of(node["config"]):
                node["config"] = with_agent(node["config"], of_agents[key_of(node["name"])])
        await check_workflow(bundle["workflows"][0])
    except (WorkflowBuilderError, ValueError) as exc:  # LangGraph refuses a graph with a ValueError
        return [str(exc)]
    return []


def _of[Kind: BaseModel](plan: Plan, kind: type[Kind]) -> list[Kind]:
    return [step for step in plan.steps if isinstance(step, kind)]


def _written(plan: Plan) -> list[Agent]:
    """The agents that the plan itself describes. What a shared one has, nobody can change in the plan."""
    return [step for step in _of(plan, Agent) if not isinstance(step, Shared)]


def _names_of(steps: Iterable[Step]) -> str:
    return " and ".join(f"'{step.name}'" for step in steps)
