"""Team (Crew) agent mode.

A CrewAI-inspired pattern where a single agent node internally orchestrates
multiple sub-agents ("team members") that collaborate on a task.

Execution flow:

1. **Mini-supervisor** -- an LLM with structured output decides which team
   member to delegate to next, providing a focused instruction.
2. **Member step** -- the selected member runs a mini ReAct loop using its
   own role prompt and tool subset.
3. **Loop** -- the mini-supervisor reviews the member's output and either
   delegates again (same or different member) or finishes.
4. **Synthesis** -- a final LLM call combines all member contributions into
   a single coherent answer.

When ``delegation == "allow"``, the mini-supervisor may route a member's
explicit delegation request to another member within the same round.

The public entry point is :func:`run_crew`.  It returns the same
``(new_messages, status, pending_guard)`` tuple that the solo and
plan-execute modes do.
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

DEFAULT_MAX_ROUNDS = 5
MAX_TOOL_ROUNDS_PER_MEMBER = 10
_MAX_CONSECUTIVE_LLM_FAILURES = 2


class CrewRouting(BaseModel):
    """Structured output the crew mini-supervisor must produce each round."""

    next_member: str = Field(
        "",
        description=(
            "Name of the team member to delegate to next. "
            "Must match one of the registered member names, or empty to finish."
        ),
    )
    instruction: str = Field(
        "",
        description="Specific instruction for the chosen member describing what to do.",
    )
    finish: bool = Field(
        False,
        description="True when the task is complete and no more delegation is needed.",
    )


def _build_crew_supervisor_prompt(
    base_system_prompt: str,
    members: list[dict[str, Any]],
    delegation: str,
    max_rounds: int,
) -> str:
    """Build the system prompt for the crew's internal mini-supervisor."""
    member_descriptions = "\n".join(
        f"  - **{m['name']}**: {m['role']}"
        + (f" (tools: {', '.join(m.get('tools', []))})" if m.get("tools") else "")
        for m in members
    )
    member_names = [m["name"] for m in members]

    delegation_rule = (
        "Team members MAY request help from other members. "
        "If a member explicitly asks for another member's help, you SHOULD delegate to that member next."
        if delegation == "allow"
        else "Delegation between members is DISABLED. "
        "Each member works independently; ignore any delegation requests from members."
    )

    supervisor_section = (
        f"\n\n## Team Orchestration\n"
        f"You are the internal coordinator for a team of specialists. "
        f"Your job is to delegate tasks to the right team member and synthesize their work.\n\n"
        f"### Team Members\n{member_descriptions}\n\n"
        f"### Rules\n"
        f"- Registered member names: {member_names}\n"
        f"- `next_member` MUST be one of the registered names, or empty when finishing.\n"
        f"- Maximum delegation rounds: {max_rounds}\n"
        f"- {delegation_rule}\n"
        f"- On each round, review all previous member outputs before deciding the next step.\n"
        f"- Set `finish=true` when the team has gathered enough information to answer the original request.\n"
        f"- Provide a clear, focused `instruction` for each delegation so the member knows exactly what to do."
    )

    return (base_system_prompt + supervisor_section) if base_system_prompt else supervisor_section.lstrip()


def _build_member_tool_map(
    member_tool_ids: list[str],
    full_tool_map: dict[str, Any],
    tool_name_to_skill_id: dict[str, str],
) -> dict[str, Any]:
    """Filter the parent agent's tool map to only tools belonging to this member."""
    if not member_tool_ids:
        return dict(full_tool_map)

    allowed_ids = set(member_tool_ids)
    return {
        name: tool
        for name, tool in full_tool_map.items()
        if tool_name_to_skill_id.get(name, "") in allowed_ids
    }


async def run_crew(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    llm_with_tools: Any,
    llm_followup: Any,
    tool_map: dict[str, Any],
    tool_name_to_skill_id: dict[str, str],
    node_name: str,
    crew_config: dict[str, Any],
    guard_configs: dict[str, dict[str, Any]] | None = None,
    approved_tools: set[str] | None = None,
    execute_tool_calls_fn: Any = None,
    normalize_content_fn: Any = None,
    has_tool_calls_fn: Any = None,
    invoke_fn: Any = None,
    GuardApprovalRequired: type[Exception] | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Run the Team (Crew) loop.

    Returns ``(new_messages, status, pending_guard)`` so the caller can
    build the final state update dict.
    """
    guard_configs = guard_configs or {}
    approved_tools = approved_tools or set()

    members = crew_config.get("members", [])
    delegation = crew_config.get("delegation", "deny")
    max_rounds = crew_config.get("max_rounds", DEFAULT_MAX_ROUNDS)

    if not members:
        logger.warning(
            "Agent '%s': crew has no members, falling back to solo-style response",
            node_name,
        )
        fallback = AIMessage(content="Crew mode has no team members configured.")
        return [fallback], "success:crew_empty_fallback", []

    member_lookup = {m["name"]: m for m in members}
    supervisor_prompt = _build_crew_supervisor_prompt(
        system_prompt, members, delegation, max_rounds,
    )
    structured_llm = llm.with_structured_output(CrewRouting, method="function_calling")

    all_new_messages: list[Any] = []
    member_results: list[str] = []
    pending_guard: list[dict[str, Any]] = []
    status = "success"

    supervisor_context: list[Any] = [SystemMessage(content=supervisor_prompt)]
    supervisor_context.extend(m for m in messages if not isinstance(m, SystemMessage))

    for round_idx in range(1, max_rounds + 1):
        logger.info(
            "Agent '%s': crew round %d/%d", node_name, round_idx, max_rounds,
        )

        try:
            routing: CrewRouting = await structured_llm.ainvoke(supervisor_context)
        except Exception as e:
            logger.error(
                "Agent '%s': crew supervisor routing failed: %s",
                node_name, e, exc_info=True,
            )
            all_new_messages.append(
                AIMessage(content=f"Crew routing failed: {str(e)[:200]}")
            )
            status = f"failure:crew_routing:{str(e)[:100]}"
            break

        if routing.finish or not routing.next_member:
            logger.info("Agent '%s': crew supervisor decided to finish", node_name)
            decision_msg = AIMessage(
                content=f"[Crew round {round_idx}] Finishing — all members have contributed.",
            )
            all_new_messages.append(decision_msg)
            supervisor_context.append(decision_msg)
            break

        member_name = routing.next_member
        member = member_lookup.get(member_name)
        if member is None:
            logger.warning(
                "Agent '%s': crew supervisor requested unknown member '%s'",
                node_name, member_name,
            )
            correction = HumanMessage(
                content=(
                    f"Member '{member_name}' does not exist. "
                    f"Available members: {list(member_lookup.keys())}. Try again."
                ),
            )
            all_new_messages.append(correction)
            supervisor_context.append(correction)
            continue

        delegation_msg = AIMessage(
            content=(
                f"[Crew round {round_idx}] Delegating to '{member_name}': "
                f"{routing.instruction}"
            ),
        )
        all_new_messages.append(delegation_msg)
        supervisor_context.append(delegation_msg)

        member_tool_map = _build_member_tool_map(
            member.get("tools", []), tool_map, tool_name_to_skill_id,
        )

        step_msgs, step_status, step_guard = await _run_member_step(
            member=member,
            instruction=routing.instruction,
            base_messages=messages,
            system_prompt=system_prompt,
            llm_with_tools=llm_with_tools,
            llm_followup=llm_followup,
            tool_map=member_tool_map,
            node_name=node_name,
            guard_configs=guard_configs,
            approved_tools=approved_tools,
            execute_tool_calls_fn=execute_tool_calls_fn,
            normalize_content_fn=normalize_content_fn,
            has_tool_calls_fn=has_tool_calls_fn,
            invoke_fn=invoke_fn,
            GuardApprovalRequired=GuardApprovalRequired,
            tool_name_to_skill_id=tool_name_to_skill_id,
        )
        all_new_messages.extend(step_msgs)

        if step_guard:
            pending_guard.extend(step_guard)
            status = step_status
            break

        if "failure" in step_status:
            status = step_status
            break

        last_content = extract_last_ai_text(step_msgs)
        result_summary = f"[{member_name}] {last_content}"
        member_results.append(result_summary)

        feedback = HumanMessage(content=f"Result from '{member_name}': {last_content}")
        supervisor_context.append(feedback)
    else:
        logger.warning(
            "Agent '%s': crew reached max rounds (%d)", node_name, max_rounds,
        )

    if not pending_guard and "failure" not in status and member_results:
        synth_msgs = await _synthesize_crew(
            messages=messages,
            system_prompt=system_prompt,
            llm=llm,
            member_results=member_results,
        )
        all_new_messages.extend(synth_msgs)

    return all_new_messages, status, pending_guard


async def _run_member_step(
    *,
    member: dict[str, Any],
    instruction: str,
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
    tool_name_to_skill_id: dict[str, str] | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Execute a single crew member's task via a mini ReAct loop.

    Returns ``(step_messages, status, pending_guard)``.
    """
    if invoke_fn is None:
        from app.utils.llm_compat.gemini import GeminiInvokeStrategy
        invoke_fn = GeminiInvokeStrategy().invoke_with_retry

    member_name = member["name"]
    member_role = member.get("role", "")

    member_system = (
        f"{system_prompt}\n\n"
        f"You are '{member_name}', a team member with the following role:\n{member_role}\n\n"
        f"Focus only on the specific instruction given to you. "
        f"Use your available tools to accomplish the task."
        if system_prompt
        else (
            f"You are '{member_name}', a team member with the following role:\n{member_role}\n\n"
            f"Focus only on the specific instruction given to you. "
            f"Use your available tools to accomplish the task."
        )
    )

    step_instruction = HumanMessage(
        content=f"[Task for {member_name}] {instruction}",
    )

    step_context: list[Any] = [SystemMessage(content=member_system)]
    step_context.extend(m for m in base_messages if not isinstance(m, SystemMessage))
    step_context.append(step_instruction)

    new_messages: list[Any] = [step_instruction]
    pending_guard: list[dict[str, Any]] = []
    status = "success"

    recovery = ToolRecoveryMiddleware(
        tool_map=tool_map,
        node_name=node_name,
        tool_name_to_skill_id=tool_name_to_skill_id,
    )

    if tool_map:
        effective_llm = llm_with_tools
    else:
        effective_llm = llm_followup

    try:
        response = await invoke_fn(effective_llm, step_context, node_name=node_name)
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
            and rounds < MAX_TOOL_ROUNDS_PER_MEMBER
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
                    "Agent '%s' member '%s' LLM follow-up failed (%d/%d, round %d): %s",
                    node_name, member_name,
                    consecutive_llm_failures, _MAX_CONSECUTIVE_LLM_FAILURES,
                    rounds, llm_exc,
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
            "Agent '%s' member '%s' failed: %s",
            node_name, member_name, e, exc_info=True,
        )
        reason = str(e)[:200]
        new_messages.append(
            AIMessage(content=f"Member '{member_name}' failed: {reason}"),
        )
        return new_messages, f"failure:{reason}", []

    return new_messages, status, []


async def _synthesize_crew(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    member_results: list[str],
) -> list[Any]:
    """Combine all member contributions into a final coherent answer."""
    results_block = "\n\n".join(member_results)
    synthesis_instruction = HumanMessage(
        content=(
            "All team members have completed their tasks. Here are their results:\n\n"
            f"{results_block}\n\n"
            "Synthesize these results into a single, coherent final answer "
            "for the original request. Preserve key details and insights from "
            "each member's contribution."
        ),
    )

    synth_context: list[Any] = []
    if system_prompt:
        synth_context.append(SystemMessage(content=system_prompt))
    synth_context.extend(m for m in messages if not isinstance(m, SystemMessage))
    synth_context.append(synthesis_instruction)

    try:
        response = await llm.ainvoke(synth_context)
        return [synthesis_instruction, response]
    except Exception as e:
        logger.error("Crew synthesis failed: %s", e, exc_info=True)
        return [
            synthesis_instruction,
            AIMessage(content=f"Crew synthesis failed: {str(e)[:200]}"),
        ]


