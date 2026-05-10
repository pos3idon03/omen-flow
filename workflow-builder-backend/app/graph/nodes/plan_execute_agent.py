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

from typing import Any

from pydantic import BaseModel, Field
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.graph.nodes.agent_node.tool_recovery_middleware import ToolRecoveryMiddleware
from app.utils.image_upload import extract_and_upload_images
from app.utils.llm_compat.shared import extract_last_ai_text
from app.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_MAX_PLAN_STEPS = 10
MAX_TOOL_ROUNDS_PER_STEP = 10
_MAX_CONSECUTIVE_LLM_FAILURES = 2
_MAX_PRIOR_STEP_SUMMARY_CHARS = 30_000

_DOWNLOAD_TOOLS = frozenset({
    "get_excel_download_link",
    "get_powerpoint_download_link",
    "get_pdf_download_link",
    "get_document_download_link",
})

_CREATION_PREFIXES = ("excel_", "powerpoint_", "pdf_", "document_")


def _extract_completed_tool_names(messages: list[Any]) -> list[str]:
    """Extract unique names of tools that returned non-error results."""
    names: list[str] = []
    for m in messages:
        if not isinstance(m, ToolMessage):
            continue
        name = getattr(m, "name", "")
        content = getattr(m, "content", "") or ""
        if name and not content.startswith("Error") and name not in names:
            names.append(name)
    return names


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
    approved_tools: set[str] | None = None,
    execute_tool_calls_fn: Any = None,
    normalize_content_fn: Any = None,
    has_tool_calls_fn: Any = None,
    invoke_fn: Any = None,
    GuardApprovalRequired: type[Exception] | None = None,
    tool_name_to_skill_id: dict[str, str] | None = None,
    tool_metadata: list[dict[str, str]] | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Run the Plan & Execute loop.

    Returns ``(new_messages, status, pending_guard)`` so the caller can
    build the final state update dict.
    """
    guard_configs = guard_configs or {}
    approved_tools = approved_tools or set()

    plan_messages, plan_steps = await _generate_plan(
        messages=messages,
        system_prompt=system_prompt,
        llm=llm,
        max_plan_steps=max_plan_steps,
    )

    if not plan_steps:
        logger.warning(
            "Agent '%s': planner produced no steps, falling back to solo",
            node_name,
        )
        return plan_messages, "success:plan_empty_fallback", []

    step_results: list[str] = []
    all_new_messages: list[Any] = list(plan_messages)
    pending_guard: list[dict[str, Any]] = []
    succeeded_count = 0
    failed_count = 0
    prior_step_summaries: list[str] = []
    completed_tools_across_steps: list[str] = []

    for idx, step in enumerate(plan_steps, 1):
        logger.info(
            "Agent '%s': executing plan step %d/%d: %s",
            node_name, idx, len(plan_steps), step,
        )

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
            approved_tools=approved_tools,
            execute_tool_calls_fn=execute_tool_calls_fn,
            normalize_content_fn=normalize_content_fn,
            has_tool_calls_fn=has_tool_calls_fn,
            invoke_fn=invoke_fn,
            GuardApprovalRequired=GuardApprovalRequired,
            prior_step_summaries=prior_step_summaries,
            completed_tools_across_steps=completed_tools_across_steps,
            tool_name_to_skill_id=tool_name_to_skill_id,
            tool_metadata=tool_metadata,
        )
        all_new_messages.extend(step_msgs)

        step_tool_names = _extract_completed_tool_names(step_msgs)
        for name in step_tool_names:
            if name not in completed_tools_across_steps:
                completed_tools_across_steps.append(name)

        if step_guard:
            pending_guard.extend(step_guard)
            break

        last_content = extract_last_ai_text(step_msgs)

        if "failure" in step_status:
            failed_count += 1
            step_results.append(
                f"Step {idx} ({step}): FAILED — {last_content}"
            )
            prior_step_summaries.append(
                f"Step {idx} ({step}): FAILED — {last_content}"
            )
            continue

        succeeded_count += 1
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
            break

    if pending_guard:
        status = f"guard_pending:{pending_guard[0].get('tool_name', 'unknown')}"
    elif failed_count and not succeeded_count:
        status = f"failure:all {failed_count} steps failed"
    elif failed_count:
        status = "success:partial"
    else:
        status = "success"

    if not pending_guard and step_results:
        synth_msgs = await _synthesize(
            messages=messages,
            system_prompt=system_prompt,
            llm=llm,
            step_results=step_results,
        )
        all_new_messages.extend(synth_msgs)

    return all_new_messages, status, pending_guard


async def _generate_plan(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    max_plan_steps: int,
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
        result: PlanResult = await planner_llm.ainvoke(plan_messages)
        steps = result.steps[:max_plan_steps]

        plan_text = "Plan:\n" + "\n".join(
            f"  {i}. {s}" for i, s in enumerate(steps, 1)
        )
        logger.info("Agent generated plan with %d steps", len(steps))
        new_messages.append(AIMessage(content=plan_text))
        return new_messages, steps

    except Exception as e:
        logger.error("Planning phase failed: %s", e, exc_info=True)
        new_messages.append(
            AIMessage(content=f"Planning failed: {str(e)[:200]}")
        )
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
    approved_tools: set[str],
    execute_tool_calls_fn: Any,
    normalize_content_fn: Any,
    has_tool_calls_fn: Any,
    invoke_fn: Any = None,
    GuardApprovalRequired: type[Exception] | None = None,
    prior_step_summaries: list[str] | None = None,
    completed_tools_across_steps: list[str] | None = None,
    tool_name_to_skill_id: dict[str, str] | None = None,
    tool_metadata: list[dict[str, str]] | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Execute a single plan step via a mini ReAct loop.

    When *prior_step_summaries* is provided, the results of earlier plan
    steps are injected as a ``SystemMessage`` so the LLM can reuse data
    (e.g. document content) obtained in previous steps instead of
    redundantly calling tools again.

    When *completed_tools_across_steps* is provided, the names of tools
    that already succeeded in earlier steps are listed so the LLM does
    not redundantly re-call creation tools.

    Follow-up LLM failures are caught individually so the loop can recover
    from transient errors (up to ``_MAX_CONSECUTIVE_LLM_FAILURES``).

    Returns ``(step_messages, status, pending_guard)``.
    """
    if invoke_fn is None:
        from app.utils.llm_compat.gemini import GeminiInvokeStrategy
        invoke_fn = GeminiInvokeStrategy().invoke_with_retry

    step_instruction = HumanMessage(
        content=f"Execute step {step_index}: {step}"
    )

    step_context = []
    if system_prompt:
        step_context.append(SystemMessage(content=system_prompt))
    step_context.extend(
        m for m in base_messages if not isinstance(m, SystemMessage)
    )
    if prior_step_summaries:
        summary_block = "\n\n".join(prior_step_summaries)
        if len(summary_block) > _MAX_PRIOR_STEP_SUMMARY_CHARS:
            summary_block = summary_block[-_MAX_PRIOR_STEP_SUMMARY_CHARS:]

        tools_warning = ""
        if completed_tools_across_steps:
            creation_tools = [
                t for t in completed_tools_across_steps
                if t.startswith(_CREATION_PREFIXES)
            ]
            if creation_tools:
                tools_warning = (
                    f"\n\nTools already executed successfully in prior steps: "
                    f"{', '.join(completed_tools_across_steps)}. "
                    f"Do NOT re-call these creation/editing tools: "
                    f"{', '.join(creation_tools)}. "
                    f"The files they produced already exist."
                )

        step_context.append(SystemMessage(
            content=(
                f"[Results from prior plan steps — use this data instead of "
                f"re-calling tools that were already executed]\n\n{summary_block}"
                f"{tools_warning}"
            ),
        ))
    # Inject step-specific tool instructions based on step text
    if tool_metadata:
        from app.features.workflow.tool_relevance import score_tool_relevance
        from app.features.workflow.prompt_builder import build_tool_instructions
        step_sources = score_tool_relevance(step, tool_metadata)
        if step_sources:
            step_tool_ref = build_tool_instructions(tool_metadata, step_sources)
            if step_tool_ref:
                step_context.append(SystemMessage(content=step_tool_ref))
                logger.info(
                    "Agent '%s' step %d: injected instructions for %s",
                    node_name, step_index, ", ".join(sorted(step_sources)),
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
        response = await invoke_fn(llm_with_tools, step_context, node_name=node_name)
        if normalize_content_fn:
            response = normalize_content_fn(response)
        response = await extract_and_upload_images(response)
        new_messages.append(response)

        rounds = 0
        consecutive_llm_failures = 0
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
                approved_tools=approved_tools,
            )

            recovery_action = await recovery.process_tool_results(tool_results)
            new_messages.extend(tool_results)

            if recovery_action.type == "escalate":
                pending_guard = [recovery_action.escalation_data]
                new_messages.extend(recovery_action.extra_messages)
                status = f"tool_failure_escalation:{recovery_action.failed_tool}"
                return new_messages, status, pending_guard

            if recovery_action.extra_messages:
                new_messages.extend(recovery_action.extra_messages)

            full_history = step_context + new_messages[1:]

            from app.utils.document_context_pruner import prune_document_page_messages
            full_history = prune_document_page_messages(full_history)

            try:
                response = await invoke_fn(llm_followup, full_history, node_name=node_name)
                consecutive_llm_failures = 0
            except Exception as llm_exc:
                if GuardApprovalRequired and isinstance(llm_exc, GuardApprovalRequired):
                    raise
                consecutive_llm_failures += 1
                logger.warning(
                    "Agent '%s' step %d LLM follow-up failed (%d/%d): %s",
                    node_name, step_index,
                    consecutive_llm_failures, _MAX_CONSECUTIVE_LLM_FAILURES,
                    llm_exc,
                )
                if consecutive_llm_failures >= _MAX_CONSECUTIVE_LLM_FAILURES:
                    raise
                response = AIMessage(
                    content=(
                        "The previous tool results could not be processed due to a "
                        "temporary error. Let me try a different approach."
                    ),
                )

            if normalize_content_fn:
                response = normalize_content_fn(response)
            response = await extract_and_upload_images(response)
            new_messages.append(response)

    except Exception as e:
        if GuardApprovalRequired and isinstance(e, GuardApprovalRequired):
            pending_guard = [e.guard_data]
            blocked_tool = e.guard_data.get("tool_name", "unknown")
            response = AIMessage(
                content=f"Action '{blocked_tool}' requires human approval. Waiting for approval.",
            )
            new_messages.append(response)
            return new_messages, f"guard_pending:{blocked_tool}", pending_guard

        logger.error(
            "Agent '%s' step %d failed: %s", node_name, step_index, e,
            exc_info=True,
        )
        reason = str(e)[:200]
        new_messages.append(
            AIMessage(content=f"Step {step_index} failed: {reason}")
        )
        return new_messages, f"failure:{reason}", []

    return new_messages, status, []


async def _synthesize(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    step_results: list[str],
) -> list[Any]:
    """Combine per-step results into a final coherent answer."""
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
        response = await llm.ainvoke(synth_context)
        return [synthesis_instruction, response]
    except Exception as e:
        logger.error("Synthesis phase failed: %s", e, exc_info=True)
        return [
            synthesis_instruction,
            AIMessage(content=f"Synthesis failed: {str(e)[:200]}"),
        ]


