"""The workflow planner: one answer of a model for each message, a question or a plan that has been checked.

It saves and runs no workflow. The page imports the bundle of a proposal when the person wants it.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from functools import partial
from typing import Any, NamedTuple

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.dal import rag_dal
from app.features.agents import planning_runs
from app.features.agents.tool_catalogue import CatalogueEntry, build_tool_catalogue
from app.features.code_steps import json_in
from app.features.settings.settings_manager import get_system_decision_configs, get_system_llm_config
from app.features.tools.sandbox_tool import SandboxBusyError, is_sandbox_running
from app.features.tracing.tracing_projects import get_workflow_planner_project_name, project_scope
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.features.workflow_planner import turns
from app.features.workflow_planner.builder import build_bundle
from app.features.workflow_planner.checks import claims, find_problems, notes_for_user, try_code
from app.features.workflow_planner.plan import MAX_PLAN, Code, Plan, PlanRefusedError, check_plan
from app.features.workflow_planner.prompt import repair_text, request_text, system_prompt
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
_FAILED = "I could not make a workflow that works. This is still wrong:"
_HERE_IT_IS = "Here is the workflow."


class Answer(NamedTuple):
    say: str = ""
    plan: Any = None  # not checked
    problem: str = ""  # why it is no answer at all


def read_answer(text: str) -> Answer:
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
    if isinstance(data, dict) and ("say" in data or "plan" in data or "steps" in data):
        plan = data if "steps" in data else data.get("plan")
        said = data.get("say") if isinstance(data.get("say"), str) else ""
        if isinstance(plan, str):
            plan = json_in(plan, default=plan, strict=False) if plan.strip() not in ("", "null") else None
        said = said.replace("\x00", "").strip()
        return Answer(said, plan) if said or plan is not None else Answer(problem="The answer has neither say nor a plan.")
    if not text.strip():
        return Answer(problem="The answer is empty.")
    if text.lstrip().startswith(("{", "[", "```")) or '"steps"' in text or '"plan"' in text:
        return Answer(problem="The answer is no valid JSON object with say and plan.")
    return Answer(text.replace("\x00", "").strip())


async def plan_workflow(
    message: str, history: list[dict[str, str]], plan: dict[str, Any] | None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Progress, and then an ``answer`` with the columns of its message, or an ``error``."""
    try:
        llm = init_chat_llm_from_db(await get_system_llm_config("primary"))
        tools, has_sandbox = await build_tool_catalogue(), await is_sandbox_running()
        stores = [store["name"] for store in await rag_dal.list_stores(include_thread_scoped=False)]
        has_decision_model = bool(await get_system_decision_configs())
        not_tried = NOT_TRIED_WITH_NETWORK if sandbox_has_network() else "" if has_sandbox else NOT_TRIED
        request = [
            SystemMessage(system_prompt(tools, stores, has_decision_model=has_decision_model, has_sandbox=has_sandbox)),
            HumanMessage(request_text(message, history, plan)),
        ]
        yield _progress("Thinking about the steps")
        text = await _ask(llm, request)
        for repairs_left in reversed(range(MAX_REPAIRS + 1)):
            answer, notes = read_answer(text), []
            if not answer.problem and answer.plan is None:
                yield _answer(answer.say)
                return
            yield _progress("Checking the workflow")
            made, problems = await _checked(answer, tools)
            if made and any(isinstance(step, Code) for step in made.steps):
                if not_tried:
                    notes = [not_tried]
                else:
                    yield _progress("Trying the code")
                    problems, notes = await _tried(made)
            if made and not problems:
                yield _proposal(answer.say, made, tools, notes, has_decision_model)
                return
            if repairs_left:
                yield _progress(f"Correcting {len(problems)} problem{'s' if len(problems) > 1 else ''}")
                text = await _ask(llm, [*request, AIMessage(text[:MAX_PLAN] or "{}"), HumanMessage(repair_text(problems))])
        yield _answer("\n".join([_FAILED, *(f"- {problem}" for problem in problems)]), problems=problems)
    except Exception as exc:
        logger.error("Workflow planner failed: %s", name_for_logs(exc))
        yield {"type": "error", "content": text_for_people(exc)}


@counted_as("workflow_planner")
async def _ask(llm: Any, messages: list[Any]) -> str:
    with project_scope(get_workflow_planner_project_name()):
        return extract_text_content((await llm.ainvoke(messages)).content)


async def _checked(answer: Answer, tools: list[CatalogueEntry]) -> tuple[Plan | None, list[str]]:
    """The plan when nothing is wrong with it, or what is."""
    if answer.problem:
        return None, [answer.problem]
    try:
        plan = check_plan(answer.plan)
    except PlanRefusedError as exc:
        return None, exc.problems
    problems = await find_problems(plan, tools)
    return (None if problems else plan), problems


async def _tried(plan: Plan) -> tuple[list[str], list[str]]:
    """What is wrong with the code, and what the person has to know about the try."""
    try:
        return await try_code(plan), []
    except (SandboxNotRunningError, SandboxBusyError, TimeoutError, httpx.HTTPError) as exc:
        logger.warning("Code of a plan not tried: %s", type(exc).__name__)
        return [], [NOT_TRIED]


def _progress(text: str) -> dict[str, Any]:
    return {"type": "phase_update", "phase": "workflow", "content": text}


def _answer(content: str, message_type: str = "message", **metadata: Any) -> dict[str, Any]:
    return {"type": "answer", "content": content, "message_type": message_type, "metadata": metadata}


def _proposal(say: str, plan: Plan, tools: list[CatalogueEntry], notes: list[str], has_decision_model: bool) -> dict[str, Any]:
    return _answer(say or _HERE_IT_IS, turns.PROPOSAL, proposal={
        "plan": plan.model_dump(mode="json"),
        "bundle": build_bundle(plan, tools),
        "notes": [*notes, *notes_for_user(plan, tools, has_decision_model=has_decision_model)],
        "claims": claims(plan, tools),
    })


async def planner_to_stream(run_id: str, conversation_id: str) -> str:
    """Answer the message that the conversation waits for, on the worker. Returns how the run ended.

    The conversation has the answer before its event is told.
    """
    found = await turns.request_of(run_id, conversation_id)
    if not found:
        return await planning_runs.end_taken_back(run_id)

    async def events() -> AsyncGenerator[dict[str, Any], None]:
        async with aclosing(plan_workflow(**found)) as planned:
            async for event in planned:
                if event["type"] == "answer":
                    event = {"type": "done", "message": await turns.save_answer(run_id, conversation_id, event)}
                yield event

    return await planning_runs.tell(run_id, events(), partial(turns.save_end, run_id, conversation_id))
