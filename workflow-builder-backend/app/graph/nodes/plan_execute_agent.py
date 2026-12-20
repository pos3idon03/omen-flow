"""Plan & Execute agent mode.

Two-phase execution:

1. **Planning** -- the LLM generates a structured step-by-step plan using
   ``with_structured_output``.
2. **Execution** -- each step runs a mini ReAct loop (tool calls until the
   LLM produces a text answer for that step).
3. **Synthesis** -- a final LLM call combines per-step results into a
   single coherent answer.

The public entry point is :func:`run_plan_execute`.  It returns the same
``dict`` shape that the solo agent node does (``messages``, ``actions``,
``invocations``) so the caller in ``agent_node.py`` can use it as a
drop-in replacement for the inline ReAct loop.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.claims.corrections import made_whole
from app.features.workflow.agent_text import IF_NOT_GIVEN, failed_text, not_summed_up, note, or_what_was_found
from app.features.workflow.live_status import tell, tell_plan, titles_to_show
from app.graph.nodes.agent_node.manuals import Manuals
from app.graph.nodes.agent_node.tool_recovery_middleware import ToolRecoveryMiddleware
from app.graph.nodes.step_results import StepResult, result_of, told_within, write_down_findings
from app.models.nodes import PlanExecuteConfig
from app.utils.errors import PIIDetectedError
from app.utils.image_upload import extract_and_upload_images, keep_notice
from app.utils.llm_compat import FallbackModel, VendorAdapter, ask_for_form, ask_for_text, invoke_model
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs
from app.utils.tool_outcome import names_of, notices, writes_by_outcome

logger = get_logger(__name__)

DEFAULT_MAX_PLAN_STEPS = PlanExecuteConfig().max_plan_steps
MAX_TOOL_ROUNDS_PER_STEP = 10

_DOWNLOAD_TOOLS = frozenset({
    "get_excel_download_link",
    "get_powerpoint_download_link",
    "get_pdf_download_link",
    "get_document_download_link",
})


def _has_download_link_tool(completed: list[str]) -> bool:
    """Return True if any download-link tool completed successfully."""
    return bool(_DOWNLOAD_TOOLS & set(completed))


class PlanResult(BaseModel):
    """Structured output the planner LLM must produce."""
    steps: list[str] = Field(
        ...,
        description="Ordered list of atomic steps to accomplish the task",
        min_length=1,
    )


PLANNING_INSTRUCTIONS = (
    "You are a planning agent. Analyze the user's request and break it down "
    "into an ordered list of steps that a tool-using agent can execute "
    "one-by-one. Make at most {most} steps, and as few as the task needs: one is "
    "often enough. Everything that can be looked up together is ONE step. Do NOT "
    "add a step that only checks, compiles or sums up: the final answer is "
    "written after the last step. Plan only what the request needs, not "
    "everything that you could do. When the message says which step of a larger "
    "plan is yours, plan only your own step, and nothing that another step does. Do NOT "
    "add a step that reads or checks again what an earlier one has read, or one with "
    "a tool that does not fit the subject."
)

# The plan when none could be made. The request itself is in the messages before it, and can be very long.
WHOLE_REQUEST = "Carry out your whole task above"


# The prompt of the agent describes its whole answer, so without this each step writes all of it.
STEP_INSTRUCTIONS = (
    "## This is one step of a plan\n"
    "You are asked for one step at a time. Only the later steps read your answer to it, and the person does not. Give "
    "nothing but the findings of this step, as short as you can: each figure with its source, and each link and file "
    "name in full, as later steps know only what you write. Do not write the final answer or report, its headings or "
    "its format, and do not repeat the results of earlier steps: the final answer is written after the last step. "
    "A file that this step has to make is made whole, with everything that the task asks of it.\n"
    "Make all calls that do not depend on each other in ONE reply, such as several searches, and read several pages with "
    "one call of read_web_pages when you have it. Stop as soon as the findings answer this step. Do not look up, read or "
    "check again what earlier steps have found or read, and use no tool that does not fit the subject."
)
_STATES = {"done": "done", "failed": "failed", "active": "this step", "pending": "later"}


def _all_steps(titles: list[str], states: list[str]) -> str:
    """The whole plan for the step at work, so that it leaves the others their work. Empty when it is the only one."""
    if len(titles) < 2:
        return ""
    lines = [f"{i}. {title} ({_STATES[state]})" for i, (title, state) in enumerate(zip(titles, states), 1)]
    of_the_earlier = "" if states[0] == "active" else f" {IF_NOT_GIVEN}"
    return "\n".join([f"\n\nYour whole plan. Do only this step, and nothing of the others.{of_the_earlier}", *lines])


async def run_plan_execute(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    llm_with_tools: Any,
    llm_followup: Any,
    tool_map: dict[str, Any],
    node_name: str,
    max_plan_steps: int = DEFAULT_MAX_PLAN_STEPS,
    guard_configs: dict[str, dict[str, Any]] | None = None,
    execute_tool_calls_fn: Any = None,
    has_tool_calls_fn: Any = None,
    adapter: VendorAdapter,
    fallbacks: list[FallbackModel] | None = None,
    GuardApprovalRequired: type[Exception] | None = None,
    tool_name_to_skill_id: dict[str, str] | None = None,
    manuals: Manuals | None = None,
    pii_guard_config: dict[str, Any] | None = None,
    in_app: bool = False,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Run the Plan & Execute loop. Only ``in_app`` the person may see what tools have answered.

    Returns ``(new_messages, status, pending_guard)`` so the caller can
    build the final state update dict.
    """
    guard_configs = guard_configs or {}

    tell("planning")
    plan_messages, plan_steps = await _generate_plan(
        messages=messages,
        system_prompt=system_prompt,
        llm=llm,
        max_plan_steps=max_plan_steps,
        adapter=adapter,
        tool_names=list(tool_map),
        node_name=node_name,
        fallbacks=fallbacks,
    )

    if not plan_steps:  # blocked by the guard for personal data
        return plan_messages, "success:plan_empty_fallback", []

    results: list[StepResult] = []
    found: list[str] = []
    all_new_messages: list[Any] = list(plan_messages)
    pending_guard: list[dict[str, Any]] = []
    succeeded_count = 0
    failed_count = 0
    titles, states = titles_to_show(plan_steps), ["pending"] * len(plan_steps)

    for idx, step in enumerate(plan_steps, 1):
        logger.info(
            "Agent '%s': executing plan step %d/%d",
            node_name, idx, len(plan_steps),
        )
        states[idx - 1] = "active"
        tell_plan(titles, states)
        tell("thinking")

        step_msgs, step_status, step_guard = await _execute_step(
            step=step,
            step_index=idx,
            base_messages=messages,
            system_prompt=system_prompt,
            llm_with_tools=llm_with_tools,
            llm_followup=llm_followup,
            tool_map=tool_map,
            node_name=node_name,
            guard_configs=guard_configs,
            execute_tool_calls_fn=execute_tool_calls_fn,
            has_tool_calls_fn=has_tool_calls_fn,
            adapter=adapter,
            fallbacks=fallbacks,
            GuardApprovalRequired=GuardApprovalRequired,
            all_steps=_all_steps(titles, states),
            prior_results="\n\n".join(filter(None, (
                told_within(results), *notices(writes_by_outcome(all_new_messages)[1]),
            ))),
            tool_name_to_skill_id=tool_name_to_skill_id,
            manuals=manuals,
        )
        all_new_messages.extend(step_msgs)

        step_tool_names = names_of("done", step_msgs)
        if step_guard:
            pending_guard.extend(step_guard)
            break

        result = result_of(f"Step {idx} ({step}):", step_msgs, step_status, pii_guard_config)
        results.append(result)
        found.append(result.found(in_app=in_app))
        if result.failed:
            failed_count += 1
            states[idx - 1] = "failed"
            continue

        succeeded_count += 1
        states[idx - 1] = "done"

        if _has_download_link_tool(step_tool_names):
            logger.info(
                "Agent '%s': download-link tool completed in step %d/%d, "
                "skipping remaining plan steps",
                node_name, idx, len(plan_steps),
            )
            del states[idx:]  # they are not done, and nobody will do them: the list ends here
            break

    tell_plan(titles, states)  # while a reviewer is asked, the step stays active

    if pending_guard:
        status = "guard_pending"
    elif failed_count and not succeeded_count:
        status = f"failure:all {failed_count} steps failed"
    elif failed_count:
        status = "success:partial"
    else:
        status = "success"

    if not pending_guard and results:
        tell("writing")
        synth_msgs = await _synthesize(
            messages=messages,
            system_prompt=system_prompt,
            llm=llm,
            step_results=[result.told() for result in results],
            found=found,
            pii_guard_config=pii_guard_config,
            adapter=adapter,
            fallbacks=fallbacks,
            tool_names=list(tool_map),
        )
        all_new_messages.extend(synth_msgs)

    return all_new_messages, status, pending_guard


async def _generate_plan(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    max_plan_steps: int,
    adapter: VendorAdapter,
    tool_names: list[str],
    node_name: str,
    fallbacks: list[FallbackModel] | None,
) -> tuple[list[Any], list[str]]:
    """Ask the models for a structured plan. Without one the whole request is the only step.

    There are no steps only when the guard for personal data blocks the request: nothing is done then.
    """
    planning_prompt = f"{system_prompt}\n\n{PLANNING_INSTRUCTIONS.format(most=max_plan_steps)}".lstrip()

    plan_messages = [SystemMessage(content=planning_prompt)] + [
        m for m in messages if not isinstance(m, SystemMessage)
    ]

    steps: list[str] = []
    try:
        result = await ask_for_form(llm, PlanResult, plan_messages, adapter, tool_names, node_name=node_name, fallbacks=fallbacks)
        steps = [step for step in result.steps if step.strip()][:max_plan_steps]
    except PIIDetectedError as e:
        logger.error("Planning phase failed: %s", name_for_logs(e))
        return [AIMessage(content=failed_text(e))], []
    except Exception as e:
        logger.error("Planning phase failed: %s", name_for_logs(e))

    if not steps:
        logger.warning("No plan was made, the whole request is the only step")
        steps = [WHOLE_REQUEST]
    logger.info("Agent generated plan with %d steps", len(steps))
    plan_text = "Plan:\n" + "\n".join(f"  {i}. {s}" for i, s in enumerate(steps, 1))
    return [note(plan_text)], steps


async def _execute_step(
    *,
    step: str,
    step_index: int,
    base_messages: list[Any],
    system_prompt: str,
    llm_with_tools: Any,
    llm_followup: Any,
    tool_map: dict[str, Any],
    node_name: str,
    guard_configs: dict[str, dict[str, Any]],
    execute_tool_calls_fn: Any,
    has_tool_calls_fn: Any,
    adapter: VendorAdapter,
    fallbacks: list[FallbackModel] | None = None,
    GuardApprovalRequired: type[Exception] | None = None,
    prior_results: str = "",
    all_steps: str = "",
    tool_name_to_skill_id: dict[str, str] | None = None,
    manuals: Manuals | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Execute a single plan step via a mini ReAct loop.

    When *prior_results* is provided, the results of earlier plan
    steps are added to the system prompt so the LLM can reuse data
    (e.g. document content) obtained in previous steps instead of
    redundantly calling tools again.

    Returns ``(step_messages, status, pending_guard)``.
    """
    async def ask(model: Any, given: list[Any]) -> AIMessage:
        if manuals:
            given = manuals.added_to(given, new_messages, tool_map, step)
        return made_whole(await invoke_model(
            model, given, adapter=adapter, node_name=node_name, fallbacks=fallbacks, available_tool_names=list(tool_map),
        ), given)

    step_instruction = HumanMessage(
        content=f"Execute step {step_index}: {step}"
    )

    step_prompt = system_prompt
    if prior_results:
        step_prompt = (
            f"{step_prompt}\n\n"
            f"[Results from prior plan steps — use this data instead of "
            f"re-calling tools that were already executed]\n\n{prior_results}"
        ).lstrip()

    step_prompt = f"{step_prompt}\n\n{STEP_INSTRUCTIONS}{all_steps}".lstrip()

    # One system message, as not every vendor takes a second one.
    step_context: list[Any] = [SystemMessage(content=step_prompt)]
    step_context.extend(
        m for m in base_messages if not isinstance(m, SystemMessage)
    )
    step_context.append(step_instruction)

    new_messages: list[Any] = [step_instruction]
    pending_guard: list[dict[str, Any]] = []
    status = "success"

    recovery = ToolRecoveryMiddleware(
        tool_map=tool_map,
        node_name=node_name,
        tool_name_to_skill_id=tool_name_to_skill_id,
    )

    try:
        response = await ask(llm_with_tools, step_context)
        response = await extract_and_upload_images(response)
        new_messages.append(response)

        rounds = 0
        while (
            tool_map
            and has_tool_calls_fn
            and has_tool_calls_fn(response)
            and rounds < MAX_TOOL_ROUNDS_PER_STEP
        ):
            rounds += 1
            tool_results = await execute_tool_calls_fn(
                response.tool_calls, tool_map, node_name,
                guard_configs=guard_configs,
            )

            recovery_action = await recovery.process_tool_results(tool_results)
            new_messages.extend(tool_results)

            if recovery_action.type == "escalate":
                pending_guard = [{"ask": recovery_action.escalation_data}]
                new_messages.extend(recovery_action.extra_messages)
                status = f"tool_failure_escalation:{recovery_action.failed_tool}"
                return new_messages, status, pending_guard

            if recovery_action.extra_messages:
                new_messages.extend(recovery_action.extra_messages)

            full_history = step_context + new_messages[1:]

            from app.utils.document_context_pruner import prune_document_page_messages
            full_history = prune_document_page_messages(full_history)

            response = await ask(llm_followup, full_history)
            response = await extract_and_upload_images(response)
            new_messages.append(response)

        await write_down_findings(
            llm_followup, step_context, new_messages, adapter=adapter, tool_names=list(tool_map), node_name=node_name,
            fallbacks=fallbacks,
        )

    except Exception as e:
        if GuardApprovalRequired and isinstance(e, GuardApprovalRequired):
            new_messages.extend(e.results)
            return new_messages, f"guard_pending:{e.tool_name}", e.waiting

        logger.error(
            "Agent '%s' step %d failed: %s", node_name, step_index, name_for_logs(e),
        )
        new_messages.append(AIMessage(content=failed_text(e)))
        return new_messages, f"failure:{type(e).__name__}", []

    return new_messages, status, []


async def _synthesize(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    step_results: list[str],
    adapter: VendorAdapter,
    tool_names: list[str],
    fallbacks: list[FallbackModel] | None = None,
    found: Sequence[str] = (),
    pii_guard_config: dict[str, Any] | None = None,
) -> list[Any]:
    """Combine per-step results into a final coherent answer. ``found`` is what is told when that fails."""
    results_block = "\n\n".join(step_results)
    synthesis_instruction = HumanMessage(
        content=(
            "All plan steps have been executed. Here are the results:\n\n"
            f"{results_block}\n\n"
            "Synthesize these results into a single, coherent final answer "
            "to the task you were given."
        ),
    )

    synth_context = []
    if system_prompt:
        synth_context.append(SystemMessage(content=system_prompt))
    synth_context.extend(
        m for m in messages if not isinstance(m, SystemMessage)
    )
    synth_context.append(synthesis_instruction)

    try:
        response = await ask_for_text(llm, synth_context, adapter, tool_names, fallbacks=fallbacks)
        response = or_what_was_found(response, found, pii_guard_config)
        response.content = keep_notice(response.content, step_results)
        return [synthesis_instruction, response]
    except Exception as e:
        logger.error("Synthesis phase failed: %s", name_for_logs(e))
        return [synthesis_instruction, AIMessage(content=not_summed_up(e, found, pii_guard_config))]


