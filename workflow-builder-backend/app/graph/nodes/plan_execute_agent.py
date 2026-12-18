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
from app.features.workflow.agent_text import failed_text, not_summed_up, note, or_what_was_found
from app.features.workflow.live_status import tell, tell_plan, titles_to_show
from app.graph.nodes.agent_node.manuals import Manuals
from app.graph.nodes.agent_node.tool_recovery_middleware import ToolRecoveryMiddleware
from app.utils.image_upload import extract_and_upload_images, keep_notice
from app.utils.llm_compat import FallbackModel, VendorAdapter, ask_for_text, extract_last_ai_text, invoke_model
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs
from app.utils.tool_outcome import changes_outside, names_of, notices, writes_by_outcome

logger = get_logger(__name__)

DEFAULT_MAX_PLAN_STEPS = 10
MAX_TOOL_ROUNDS_PER_STEP = 10
_MAX_PRIOR_STEP_SUMMARY_CHARS = 30_000

_DOWNLOAD_TOOLS = frozenset({
    "get_excel_download_link",
    "get_powerpoint_download_link",
    "get_pdf_download_link",
    "get_document_download_link",
})

_CREATION_PREFIXES = ("excel_", "powerpoint_", "pdf_", "word_", "document_")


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
    "into a concise, ordered list of atomic steps that a tool-using agent "
    "can execute one-by-one. Each step should be a single, clear action. "
    "Do NOT include steps that are purely observational — every step should "
    "advance toward the goal. Keep the plan as short as possible while "
    "being complete."
)


# The prompt of the agent describes its whole answer, so without this each step writes all of it.
STEP_INSTRUCTIONS = (
    "## This is one step of a plan\n"
    "You are asked for one step at a time. Only the later steps read your answer to it, and the person does not. Give "
    "nothing but the findings of this step, as short as you can: each figure with its source, and each link and file "
    "name in full, as later steps know only what you write. Do not write the final answer or report, its headings or "
    "its format, and do not repeat the results of earlier steps: the final answer is written after the last step. "
    "A file that this step has to make is made whole, with everything that the task asks of it."
)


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
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Run the Plan & Execute loop.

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
    )

    if not plan_steps:
        logger.warning(
            "Agent '%s': planner produced no steps, falling back to solo",
            node_name,
        )
        return plan_messages, "success:plan_empty_fallback", []

    step_results: list[str] = []
    found: list[str] = []
    all_new_messages: list[Any] = list(plan_messages)
    pending_guard: list[dict[str, Any]] = []
    succeeded_count = 0
    failed_count = 0
    prior_step_summaries: list[str] = []
    completed_tools_across_steps: list[str] = []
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
            prior_step_summaries=[*prior_step_summaries, *notices(writes_by_outcome(all_new_messages)[1])],
            completed_tools_across_steps=completed_tools_across_steps,
            tool_name_to_skill_id=tool_name_to_skill_id,
            manuals=manuals,
        )
        all_new_messages.extend(step_msgs)

        step_tool_names = names_of("done", step_msgs)
        for name in step_tool_names:
            if name not in completed_tools_across_steps:
                completed_tools_across_steps.append(name)

        if step_guard:
            pending_guard.extend(step_guard)
            break

        last_content = extract_last_ai_text(step_msgs)

        if "failure" in step_status:
            failed_count += 1
            states[idx - 1] = "failed"
            step_results.append(
                f"Step {idx} ({step}): FAILED — {last_content}"
            )
            prior_step_summaries.append(
                f"Step {idx} ({step}): FAILED — {last_content}"
            )
            continue

        succeeded_count += 1
        states[idx - 1] = "done"
        found.append(last_content)
        step_results.append(f"Step {idx} ({step}): {last_content}")
        prior_step_summaries.append(
            f"Step {idx} ({step}): {last_content}"
        )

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

    if not pending_guard and step_results:
        tell("writing")
        synth_msgs = await _synthesize(
            messages=messages,
            system_prompt=system_prompt,
            llm=llm,
            step_results=step_results,
            found=found,
            pii_guard_config=pii_guard_config,
            adapter=adapter,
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
) -> tuple[list[Any], list[str]]:
    """Ask the LLM to produce a structured plan."""
    planning_prompt = (
        f"{system_prompt}\n\n{PLANNING_INSTRUCTIONS}"
        if system_prompt
        else PLANNING_INSTRUCTIONS
    )

    plan_messages = [SystemMessage(content=planning_prompt)] + [
        m for m in messages if not isinstance(m, SystemMessage)
    ]

    new_messages: list[Any] = []
    try:
        planner_llm = llm.with_structured_output(PlanResult, method="function_calling")
        result: PlanResult = await planner_llm.ainvoke(adapter.prepare_messages(plan_messages, tool_names))
        steps = result.steps[:max_plan_steps]

        plan_text = "Plan:\n" + "\n".join(
            f"  {i}. {s}" for i, s in enumerate(steps, 1)
        )
        logger.info("Agent generated plan with %d steps", len(steps))
        new_messages.append(note(plan_text))
        return new_messages, steps

    except Exception as e:
        logger.error("Planning phase failed: %s", name_for_logs(e))
        new_messages.append(AIMessage(content=failed_text(e)))
        return new_messages, []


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
    prior_step_summaries: list[str] | None = None,
    completed_tools_across_steps: list[str] | None = None,
    tool_name_to_skill_id: dict[str, str] | None = None,
    manuals: Manuals | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Execute a single plan step via a mini ReAct loop.

    When *prior_step_summaries* is provided, the results of earlier plan
    steps are added to the system prompt so the LLM can reuse data
    (e.g. document content) obtained in previous steps instead of
    redundantly calling tools again.

    When *completed_tools_across_steps* is provided, the names of tools
    that already succeeded in earlier steps are listed so the LLM does
    not redundantly re-call creation tools.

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
    if prior_step_summaries:
        summary_block = "\n\n".join(prior_step_summaries)
        if len(summary_block) > _MAX_PRIOR_STEP_SUMMARY_CHARS:
            summary_block = summary_block[-_MAX_PRIOR_STEP_SUMMARY_CHARS:]

        tools_warning = ""
        if completed_tools_across_steps:
            creation_tools = [
                t for t in completed_tools_across_steps
                if t.startswith(_CREATION_PREFIXES) and changes_outside(t)
            ]
            if creation_tools:
                tools_warning = (
                    f"\n\nTools already executed successfully in prior steps: "
                    f"{', '.join(completed_tools_across_steps)}. "
                    f"Do NOT re-call these creation/editing tools: "
                    f"{', '.join(creation_tools)}. "
                    f"The files they produced already exist."
                )

        step_prompt = (
            f"{step_prompt}\n\n"
            f"[Results from prior plan steps — use this data instead of "
            f"re-calling tools that were already executed]\n\n{summary_block}"
            f"{tools_warning}"
        ).lstrip()

    step_prompt = f"{step_prompt}\n\n{STEP_INSTRUCTIONS}".lstrip()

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
            "for the original request."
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
        response = await ask_for_text(llm, synth_context, adapter, tool_names)
        response = or_what_was_found(response, found, pii_guard_config)
        response.content = keep_notice(response.content, step_results)
        return [synthesis_instruction, response]
    except Exception as e:
        logger.error("Synthesis phase failed: %s", name_for_logs(e))
        return [synthesis_instruction, AIMessage(content=not_summed_up(e, found, pii_guard_config))]


