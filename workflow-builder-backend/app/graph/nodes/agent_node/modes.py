"""Starts an agent in its mode, for its first attempt at a task and for a second one."""

import functools
from dataclasses import dataclass, field
from typing import Any, Callable

from langchain_core.messages import HumanMessage, SystemMessage

from app.features.guardrails.pii_guardrails import text_to_search_with
from app.features.workflow.agent_text import mark_parts
from app.features.workflow.deep_agent_runner import run_deep_agent
from app.features.workflow.pause_gate import can_pause
from app.graph.nodes.code_exec_agent import run_code_exec
from app.graph.nodes.crew_agent import run_crew
from app.graph.nodes.debate_agent import run_debate
from app.graph.nodes.plan_execute_agent import run_plan_execute
from app.utils.llm_compat import FallbackModel, VendorAdapter, has_tool_calls
from app.utils.logger import get_logger

from .adaptive_planner import build_plan_context, maybe_plan
from .base_prompt import with_section
from .context import for_deep_agent
from .cut_off import steps_before
from .manuals import Manuals
from .reviewed_tool import Reviews
from .schema_utils import GuardApprovalRequired
from .settings import AgentSettings
from .solo_loop import run_solo

logger = get_logger(__name__)

# A pause ends the plan or the team that was at work. The agent itself finishes it.
_GO_ON = {
    "plan_execute": (
        "Go on from here: finish the current step, carry out the remaining steps of your own plan, "
        "then give the complete final answer to the task you were given."
    ),
    "crew": (
        "Go on from here: finish the current task, do what the team still has to do for the task you were given, "
        "then give the complete final answer to it."
    ),
}

# These modes use no tools, so they get long documents as text.
WITHOUT_TOOLS = ("debate", "code_exec")

# The messages of an attempt, how it ended, and the calls that a reviewer must see before it can go on. A mode returns the
# result of every call that it made, also when it fails: from them the others know what must not be done again.
Outcome = tuple[list[Any], str, list[dict[str, Any]]]


@dataclass(frozen=True)
class AgentWork:
    """What an agent works with in one run, the same for each attempt."""

    settings: AgentSettings
    adapter: VendorAdapter
    prompt: str = field(repr=False)
    # Not in the repr: some models show their key in it.
    llm: Any = field(repr=False)
    llm_with_tools: Any = field(repr=False)
    llm_followup: Any = field(repr=False)
    fallbacks: list[FallbackModel]
    tool_map: dict[str, Any]
    guard_configs: dict[str, dict[str, Any]]
    max_tool_rounds: int
    manuals: Manuals
    skill_ids: dict[str, str]  # tool name -> the skill that it belongs to
    call_tools: Callable
    publish_status: Callable
    deep_review: Callable
    in_app: bool = False  # started by a signed-in user in our own app
    can_go_on: bool = False  # after its limit of tool rounds, with the next message of its chat
    finish_after: int | None = None  # rounds of tools, then the agent is told to finish


@dataclass(frozen=True)
class FirstAttempt:
    """What only the first attempt gets. A second one goes without it, see ``run_mode``."""

    request_text: str
    workflow_id: str
    tool_metadata: list[dict[str, Any]]  # a deep agent may get their manuals as skill files
    transcript: list[Any]  # what was said before a pause
    asked: list[Any]  # what a deep agent had asked when it paused, with the answers


def works_in_parts(mode: str | None) -> bool:
    """Whether an agent in this mode makes its answer from parts, as with a plan or a team. A solo agent speaks for itself,
    and so does one in a mode that does not exist."""
    return mode in _RUNNERS


def mode_after_a_pause(mode: str, transcript: list[Any]) -> tuple[str, list[Any]]:
    """The mode that goes on after this transcript, and the transcript with what the agent still has to do."""
    if not transcript:
        return mode, transcript
    if mode in _GO_ON:
        transcript = [*transcript, HumanMessage(content=_GO_ON[mode])]
    return "solo", transcript


async def with_solo_prompt(messages: list[Any], work: AgentWork, first: FirstAttempt) -> list[Any]:
    """These messages after the prompt of a solo agent, with a plan in it when the task is complex."""
    settings = work.settings
    steps: list[str] | None = None
    if work.tool_map and not settings.makes_media and not first.transcript and not settings.tools_optional and not steps_before(messages):
        try:
            steps = await maybe_plan(
                user_message=first.request_text,
                system_prompt=work.prompt,
                llm=work.llm,
                tool_map=work.tool_map,
                tool_metadata=work.manuals.metadata,
            )
        except Exception as exc:
            logger.warning(
                "Agent '%s' adaptive planner failed: %s",
                settings.node_name, type(exc).__name__,
            )
    prompt = with_section(work.prompt.rstrip(), build_plan_context(steps)) if steps else work.prompt
    return [SystemMessage(content=prompt), *messages] if prompt else messages


async def run_mode(mode: str, messages: list[Any], work: AgentWork, first: FirstAttempt | None) -> Outcome:
    """Let the agent make an attempt in this mode. ``first`` is None for a second one, which is given less.

    Intended: it sees nothing of the first attempt, so it gets the manual of a tool again when it uses it. And as a
    deep agent it cannot wait for a reviewer, see ``_deep_agent``.

    Only kept as it always was, nobody has decided it:

    - as a solo agent it does not know that its model makes images, nor the skills of its tools, and has no transcript,
    - as a deep agent it has neither the notes of earlier runs nor skill files.

    The messages of a solo agent begin with its prompt. The other modes put it there themselves.
    """
    said, status, waiting = await _RUNNERS.get(mode, _solo)(messages, work, first)
    if works_in_parts(mode):
        mark_parts(said if waiting else said[:-1])
    return said, status, waiting


async def _plan_execute(messages: list[Any], work: AgentWork, first: FirstAttempt | None) -> Outcome:
    return await run_plan_execute(
        messages=messages,
        system_prompt=work.prompt,
        llm=work.llm,
        llm_with_tools=work.llm_with_tools,
        llm_followup=work.llm_followup,
        tool_map=work.tool_map,
        node_name=work.settings.node_name,
        max_plan_steps=work.settings.max_plan_steps,
        guard_configs=work.guard_configs,
        execute_tool_calls_fn=work.call_tools,
        has_tool_calls_fn=has_tool_calls,
        adapter=work.adapter,
        fallbacks=work.fallbacks,
        GuardApprovalRequired=GuardApprovalRequired,
        tool_name_to_skill_id=work.skill_ids,
        manuals=work.manuals,
        pii_guard_config=work.settings.pii_guard_config,
        in_app=work.in_app,
    )


async def _crew(messages: list[Any], work: AgentWork, _first: FirstAttempt | None) -> Outcome:
    return await run_crew(
        messages=messages,
        system_prompt=work.prompt,
        llm=work.llm,
        llm_with_tools=work.llm_with_tools,
        llm_followup=work.llm_followup,
        tool_map=work.tool_map,
        tool_name_to_skill_id=work.skill_ids,
        node_name=work.settings.node_name,
        crew_config=work.settings.crew_config,
        guard_configs=work.guard_configs,
        execute_tool_calls_fn=work.call_tools,
        has_tool_calls_fn=has_tool_calls,
        adapter=work.adapter,
        fallbacks=work.fallbacks,
        GuardApprovalRequired=GuardApprovalRequired,
        manuals=work.manuals,
        pii_guard_config=work.settings.pii_guard_config,
        in_app=work.in_app,
    )


async def _debate(messages: list[Any], work: AgentWork, _first: FirstAttempt | None) -> Outcome:
    return await run_debate(
        messages=work.adapter.prepare_messages(messages, []),
        system_prompt=work.prompt,
        llm=work.llm,
        node_name=work.settings.node_name,
        debate_config=work.settings.debate_config,
        pii_guard_config=work.settings.pii_guard_config,
        adapter=work.adapter,
        fallbacks=work.fallbacks,
    )


async def _code_exec(messages: list[Any], work: AgentWork, _first: FirstAttempt | None) -> Outcome:
    return await run_code_exec(
        messages=work.adapter.prepare_messages(messages, []),
        system_prompt=work.prompt,
        llm=work.llm,
        node_name=work.settings.node_name,
        code_exec_config=work.settings.code_exec_config,
        adapter=work.adapter,
        fallbacks=work.fallbacks,
    )


async def _deep_agent(messages: list[Any], work: AgentWork, first: FirstAttempt | None) -> Outcome:
    if first:
        review_tool = functools.partial(
            work.deep_review, can_wait=can_pause(), reviews=Reviews(first.asked), max_rejections=work.max_tool_rounds,
        )
        only_first = {
            "workflow_id": first.workflow_id,
            "org_id": "default",
            "user_message": text_to_search_with(first.request_text, work.settings.pii_guard_config),
            "tool_metadata": first.tool_metadata,
        }
    else:
        # No pause after the judge: it is asked again when the node continues, and may decide otherwise.
        review_tool = functools.partial(work.deep_review, can_wait=False, reviews=Reviews([]), max_rejections=0)
        only_first = {}
    return await run_deep_agent(
        messages=for_deep_agent(messages, work.adapter, work.tool_map),
        system_prompt=work.prompt,
        llm=work.llm,
        tool_map=work.tool_map,
        node_name=work.settings.node_name,
        deep_config=work.settings.deep_agent_config,
        llm_config=work.settings.llm_config,
        review_tool=review_tool,
        with_manuals=functools.partial(work.manuals.system_message, tools=work.tool_map),
        **only_first,
    )


async def _solo(messages: list[Any], work: AgentWork, first: FirstAttempt | None) -> Outcome:
    only_first = {
        "makes_media": work.settings.makes_media,
        "tool_name_to_skill_id": work.skill_ids,
        "transcript": first.transcript,
    } if first else {}
    return await run_solo(
        messages=messages,
        llm=work.llm,
        llm_with_tools=work.llm_with_tools,
        llm_followup=work.llm_followup,
        tool_map=work.tool_map,
        node_name=work.settings.node_name,
        guard_configs=work.guard_configs,
        publish_status=work.publish_status,
        execute_tool_calls_fn=work.call_tools,
        adapter=work.adapter,
        max_tool_rounds=work.max_tool_rounds,
        max_llm_retries=work.settings.max_llm_retries,
        fallbacks=work.fallbacks,
        manuals=work.manuals,
        can_go_on=work.can_go_on and work.settings.output_format != "json",  # what reads JSON takes no offer
        finish_after=work.finish_after,
        **only_first,
    )


# The modes with a start of their own. An agent in any other one is a solo agent.
_RUNNERS: dict[str, Callable] = {
    "plan_execute": _plan_execute,
    "crew": _crew,
    "debate": _debate,
    "code_exec": _code_exec,
    "deep_agent": _deep_agent,
}
