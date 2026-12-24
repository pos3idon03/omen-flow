"""The workflow planner: one answer of a model for each message, a question, or a plan or changes that have been checked.

It saves, changes and runs no workflow. The page imports the bundle of a proposal when the person wants it, and shows where
in the editor a person makes the changes of a saved workflow.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from functools import partial
from typing import Any, NamedTuple

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.dal import rag_dal
from app.features.agents import planning_runs
from app.features.agents.tool_catalogue import CatalogueEntry, build_tool_catalogue
from app.features.code_steps import json_in
from app.features.settings.settings_manager import get_system_decision_configs, get_system_llm_config
from app.features.templates.catalogue import Artifact, artifacts_here
from app.features.tools.sandbox_tool import SandboxBusyError, is_sandbox_running
from app.features.tracing.tracing_projects import get_workflow_planner_project_name, project_scope
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.features.workflow_planner import guidance, saved_workflow, turns
from app.features.workflow_planner.builder import build_bundle
from app.features.workflow_planner.changes import Change, Made, apply_changes, check_changes
from app.features.workflow_planner.checks import claims, find_problems, go_by_images, models_of, notes_for_user, notes_on_costs, try_code
from app.features.workflow_planner.editor_fields import Known
from app.features.workflow_planner.media import Maker, makers_here
from app.features.workflow_planner.plan import MAX_PLAN, Code, Plan, PlanRefusedError, check_plan
from app.features.workflow_planner.prompt import PROMPT_OF_CHANGES, repair_text, request_text, system_prompt
from app.features.workflow_planner.saved_workflow import Graph
from app.utils.config import sandbox_has_network
from app.utils.errors import SandboxNotRunningError, text_for_people
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import counted_as
from app.utils.model_errors import name_for_logs

logger = get_logger(__name__)

MAX_REPAIRS = 2
NOT_TRIED = (
    "The code was not tried, because no sandbox was free or running, or it took too long. "
    "Test it in the editor before you approve it."
)
NOT_TRIED_WITH_NETWORK = (
    "The code was not tried, because the sandbox here can reach the network and nobody has read the code. "
    "Read it in the editor before you test and approve it."
)
_FAILED = {
    "plan": "I could not make a workflow that works. This is still wrong:",
    "changes": "I could not find changes that work. This is still wrong:",
}
_HERE_IT_IS = "Here is the workflow."
_WHAT_TO_CHANGE = "This is what to change in the editor."
ALREADY_SO = "The saved workflow is like this already. There is nothing left to change."


_A = {"plan": "a plan", "changes": "changes"}


class Answer(NamedTuple):
    say: str = ""
    plan: Any = None  # or the changes. Not checked
    problem: str = ""  # why it is no answer at all


def read_answer(text: str, holds: str = "plan") -> Answer:
    """Text without JSON is what the model says. JSON that is broken or cut off is not: nobody wants to read that.

    Real line breaks inside the texts of JSON are accepted, as small models write them.
    """
    if len(text) > MAX_PLAN:
        return Answer(problem=f"The answer is longer than {MAX_PLAN} characters. Make it shorter.")
    data = json_in(text, strict=False)
    if data is None and (at := text.find("{")) >= 0:  # with words before or after it
        try:
            data, _ = json.JSONDecoder(strict=False).raw_decode(text[at:])
        except (ValueError, RecursionError):
            data = None
    if holds == "changes" and isinstance(data, list) and data and all(isinstance(change, dict) for change in data):
        data = {holds: data}  # small models leave out what is around it
    if isinstance(data, dict) and ("say" in data or holds in data or (holds == "plan" and "steps" in data)):
        plan = data if holds == "plan" and "steps" in data else data.get(holds)
        said = data.get("say") if isinstance(data.get("say"), str) else ""
        if isinstance(plan, str):
            plan = json_in(plan, default=plan, strict=False) if plan.strip() not in ("", "null") else None
        said = said.replace("\x00", "").strip()
        if plan == [] and said:
            plan = None
        return Answer(said, plan) if said or plan is not None else Answer(problem=f"The answer has neither say nor {_A[holds]}.")
    if not text.strip():
        return Answer(problem="The answer is empty.")
    if text.lstrip().startswith(("{", "[", "```")) or any(f'"{key}"' in text for key in ("steps", holds)):
        return Answer(problem=f"The answer is no valid JSON object with say and {holds}.")
    return Answer(text.replace("\x00", "").strip())


@dataclass(frozen=True)
class _Here:
    """What this installation has, read anew for each message."""

    llm: Any
    tools: list[CatalogueEntry]
    makers: list[Maker]
    artifacts: list[Artifact]
    has_decision_model: bool
    not_tried: str  # why no code can be tried now. Empty when it can
    system_prompt: Callable[..., str]


async def _here() -> _Here:
    llm = init_chat_llm_from_db(await get_system_llm_config("primary"))
    tools, makers, has_sandbox = await build_tool_catalogue(), await makers_here(), await is_sandbox_running()
    artifacts = await artifacts_here()
    stores = [store["name"] for store in await rag_dal.list_stores(include_thread_scoped=False)]
    has_decision_model = bool(await get_system_decision_configs())
    return _Here(
        llm, tools, makers, artifacts, has_decision_model,
        NOT_TRIED_WITH_NETWORK if sandbox_has_network() else "" if has_sandbox else NOT_TRIED,
        partial(system_prompt, tools, stores, makers, artifacts, has_decision_model=has_decision_model, has_sandbox=has_sandbox),
    )


Judged = AsyncGenerator[dict[str, Any] | list[str], None]  # progress, and then the answer, or what is wrong


async def plan_workflow(
    message: str, history: list[dict[str, str]], plan: dict[str, Any] | None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Progress, and then an ``answer`` with the columns of its message, or an ``error``."""
    try:
        here = await _here()

        async def judge(answer: Answer) -> Judged:
            made, problems, notes = *await _checked(answer, here), []
            if made and any(isinstance(step, Code) for step in made.steps):
                if not here.not_tried:
                    yield _progress("Trying the code")
                problems, notes = await _tried(made, here)
            yield problems or await _proposal(answer.say, made, here, notes)

        async for event in _answer_to(here, here.system_prompt(), request_text(message, history, plan), "plan", judge):
            yield event
    except Exception as exc:
        yield _failed(exc)


async def plan_changes(
    message: str, history: list[dict[str, str]], last: list[dict[str, Any]], workflow_id: str,
) -> AsyncGenerator[dict[str, Any], None]:
    """``plan_workflow`` for a saved workflow, which is read anew and never written. ``last`` are the items proposed last."""
    try:
        here = await _here()
        saved, base = await saved_workflow.read_saved(workflow_id)
        known = await saved_workflow.known_here(here.makers)
        view, cut = saved_workflow.view_of(saved, known)

        async def judge(answer: Answer) -> Judged:
            try:
                changes = check_changes(answer.plan)
            except PlanRefusedError as exc:
                yield exc.problems
                return
            made = apply_changes(changes, saved, known, here.tools, cut)
            if made.problems:
                yield made.problems
                return
            problems, notes = await guidance.judge(saved, made, known)
            around, changed = guidance.code_to_try(saved, made, known)
            problems += guidance.without_sample(around, changed)
            if changed and not problems:
                if not here.not_tried:
                    yield _progress("Trying the code")
                problems, tried = await _tried(around, here, changed)
                notes = [*tried, *notes]
            yield problems or await _changes(answer.say, changes, saved, made, known, here, notes, workflow_id, base)

        request = request_text(message, history, workflow=view, last=guidance.last_changes(last))
        async for event in _answer_to(here, here.system_prompt(rules=PROMPT_OF_CHANGES), request, "changes", judge):
            yield event
    except Exception as exc:
        yield _failed(exc)


async def _answer_to(
    here: _Here, rules: str, request: str, holds: str, judge: Callable[[Answer], Judged],
) -> AsyncGenerator[dict[str, Any], None]:
    """Ask the model, and again with what ``judge`` finds wrong, until its answer can be used or no repair is left."""
    messages, problems = [SystemMessage(rules), HumanMessage(request)], []
    yield _progress("Thinking about the steps")
    text = await _ask(here.llm, messages)
    for repairs_left in reversed(range(MAX_REPAIRS + 1)):
        answer = read_answer(text, holds)
        if not answer.problem and answer.plan is None:
            yield _answer(answer.say)
            return
        yield _progress("Checking the workflow")
        problems = [answer.problem]
        if not answer.problem:
            async with aclosing(judge(answer)) as judged:
                async for event in judged:
                    if isinstance(event, list):
                        problems = event
                        continue
                    yield event
                    if event["type"] == "answer":
                        return
        if repairs_left:
            yield _progress(f"Correcting {len(problems)} problem{'s' if len(problems) > 1 else ''}")
            text = await _ask(here.llm, [*messages, AIMessage(text[:MAX_PLAN] or "{}"), HumanMessage(repair_text(problems))])
    yield _answer("\n".join([_FAILED[holds], *(f"- {problem}" for problem in problems)]), problems=problems)


def _failed(exc: Exception) -> dict[str, Any]:
    logger.error("Workflow planner failed: %s", name_for_logs(exc))
    return {"type": "error", "content": text_for_people(exc)}


@counted_as("workflow_planner")
async def _ask(llm: Any, messages: list[Any]) -> str:
    with project_scope(get_workflow_planner_project_name()):
        return extract_text_content((await llm.ainvoke(messages)).content)


async def _checked(answer: Answer, here: _Here) -> tuple[Plan | None, list[str]]:
    """The plan when nothing is wrong with it, or what is."""
    try:
        plan = check_plan(answer.plan)
    except PlanRefusedError as exc:
        return None, exc.problems
    problems = await find_problems(plan, here.tools, here.makers, here.artifacts)
    return (None if problems else plan), problems


async def _tried(plan: Plan, here: _Here, only: set[str] | None = None) -> tuple[list[str], list[str]]:
    """What is wrong with the code, and what the person has to know about the try."""
    if here.not_tried:
        return [], [here.not_tried]
    try:
        return await try_code(plan, only), []
    except (SandboxNotRunningError, SandboxBusyError, TimeoutError, httpx.HTTPError) as exc:
        logger.warning("Code of a plan not tried: %s", type(exc).__name__)
        return [], [NOT_TRIED]


def _progress(text: str) -> dict[str, Any]:
    return {"type": "phase_update", "phase": "workflow", "content": text}


def _answer(content: str, message_type: str = "message", **metadata: Any) -> dict[str, Any]:
    return {"type": "answer", "content": content, "message_type": message_type, "metadata": metadata}


async def _proposal(say: str, plan: Plan, here: _Here, notes: list[str]) -> dict[str, Any]:
    models = await models_of(plan, here.makers)
    return _answer(say or _HERE_IT_IS, turns.PROPOSAL, proposal={
        "plan": plan.model_dump(mode="json"),
        "bundle": build_bundle(plan, here.tools, here.makers, here.artifacts),
        "notes": [*notes, *notes_for_user(plan, here.tools, has_decision_model=here.has_decision_model), *notes_on_costs(models, go_by_images(plan, here.artifacts))],
        "claims": claims(plan, here.tools),
        "models": models,
    })


async def _changes(
    say: str, changes: list[Change], saved: Graph, made: Made, known: Known, here: _Here, notes: list[str], workflow_id: str, base: str,
) -> dict[str, Any]:
    """What the person has to do in the editor. Only a sentence when all of it is so already."""
    items = guidance.items_of(saved, made, known, here.tools)
    if not items:
        return _answer(ALREADY_SO)
    makers = guidance.new_makers(saved, made, known)
    models = await models_of(makers, here.makers)
    left_to_do = guidance.notes_on_changes(saved, made, known, here.tools, has_decision_model=here.has_decision_model)
    return _answer(say or _WHAT_TO_CHANGE, turns.CHANGES, changes={
        "workflow_id": workflow_id,
        "base": base,
        "items": items,
        "notes": [*notes, *left_to_do, *notes_on_costs(models, go_by_images(makers, here.artifacts))],
        "claims": guidance.claims_on_changes(saved, made, known, here.tools),
        "models": models,
    }, **{turns.TO_COPY: [change.model_dump(mode="json") for change in changes]})


async def planner_to_stream(run_id: str, conversation_id: str) -> str:
    """Answer the message that the conversation waits for, on the worker. Returns how the run ended.

    The conversation has the answer before its event is told.
    """
    found = await turns.request_of(run_id, conversation_id)
    if not found:
        return await planning_runs.end_taken_back(run_id)

    async def events() -> AsyncGenerator[dict[str, Any], None]:
        async with aclosing((plan_changes if "workflow_id" in found else plan_workflow)(**found)) as planned:
            async for event in planned:
                if event["type"] == "answer":
                    event = {"type": "done", "message": await turns.save_answer(run_id, conversation_id, event)}
                yield event

    return await planning_runs.tell(run_id, events(), partial(turns.save_end, run_id, conversation_id))
