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

from app.features.claims.corrections import made_whole
from app.features.skills.for_agents import READ_SKILL
from app.features.tools.attached_document_tool import READ, SEARCH
from app.features.workflow.agent_text import NO_ORDERS, failed_text, not_summed_up, note, or_what_was_found, quoted, what_was_found
from app.features.workflow.live_status import tell
from app.graph.nodes.agent_node.manuals import Manuals
from app.graph.nodes.agent_node.tool_recovery_middleware import ToolRecoveryMiddleware
from app.graph.nodes.step_results import StepResult, result_of, told_within, write_down_findings
from app.utils.errors import PIIDetectedError
from app.utils.image_upload import extract_and_upload_images, keep_notice
from app.utils.llm_compat import FallbackModel, VendorAdapter, ask_for_form, ask_for_text, invoke_model
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs
from app.utils.tool_outcome import notices, with_notices, writes_by_outcome

logger = get_logger(__name__)

DEFAULT_MAX_ROUNDS = 5
MAX_TOOL_ROUNDS_PER_MEMBER = 10
_YOUR_PART = (
    "Do the part of the task above that belongs to your role. If nothing here belongs to it, or it is already done, do "
    "nothing and say so."
)
_ROLE_CHARS = 150  # of each member, for the others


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
        f"- Set `finish=true` when the team has gathered enough information to finish the task you were given.\n"
        f"- Never give the same work twice, also not to another member or in other words: look at what is done first.\n"
        f"- Provide a clear, focused `instruction` for each delegation so the member knows exactly what to do, "
        f"and say in it what the other members do or have done, so that it leaves that to them."
    )

    return (base_system_prompt + supervisor_section) if base_system_prompt else supervisor_section.lstrip()


def _build_member_tool_map(
    member_tool_ids: list[str],
    full_tool_map: dict[str, Any],
    tool_name_to_skill_id: dict[str, str],
) -> dict[str, Any]:
    """Filter the parent agent's tool map to only tools belonging to this member.

    What opens an attached document belongs to no toolkit, and everybody may use it. So do the skills of the agent.
    """
    if not member_tool_ids:
        return dict(full_tool_map)

    allowed_ids = set(member_tool_ids)
    return {
        name: tool
        for name, tool in full_tool_map.items()
        if tool_name_to_skill_id.get(name, "") in allowed_ids or name in (READ, SEARCH, READ_SKILL)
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
    execute_tool_calls_fn: Any = None,
    has_tool_calls_fn: Any = None,
    adapter: VendorAdapter,
    fallbacks: list[FallbackModel] | None = None,
    GuardApprovalRequired: type[Exception] | None = None,
    manuals: Manuals | None = None,
    pii_guard_config: dict[str, Any] | None = None,
    in_app: bool = False,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Run the Team (Crew) loop. Only ``in_app`` the person may see what tools have answered.

    Returns ``(new_messages, status, pending_guard)`` so the caller can
    build the final state update dict.
    """
    guard_configs = guard_configs or {}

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

    all_new_messages: list[Any] = []
    results: list[StepResult] = []
    found: list[str] = []  # the same for a person
    in_order: list[str] | None = None  # the members that still have to work, when no model could choose one
    pending_guard: list[dict[str, Any]] = []
    status = "success"

    supervisor_context: list[Any] = [SystemMessage(content=supervisor_prompt)]
    supervisor_context.extend(m for m in messages if not isinstance(m, SystemMessage))

    for round_idx in range(1, max_rounds + 1):
        logger.info(
            "Agent '%s': crew round %d/%d", node_name, round_idx, max_rounds,
        )

        if in_order is None:
            try:
                routing = await ask_for_form(
                    llm, CrewRouting, supervisor_context, adapter, list(tool_map), node_name=node_name, fallbacks=fallbacks,
                )
            except Exception as e:
                logger.error("Agent '%s': crew supervisor routing failed: %s", node_name, name_for_logs(e))
                if isinstance(e, PIIDetectedError):
                    all_new_messages.append(AIMessage(content=failed_text(e)))
                    status = f"failure:crew_routing:{type(e).__name__}"
                    break
                if results:
                    status = "success:partial"
                    break
                in_order = list(member_lookup)
        if in_order is not None:  # nobody can choose: each member works once
            routing = CrewRouting(next_member=in_order.pop(0), instruction=_YOUR_PART) if in_order else CrewRouting(finish=True)

        if routing.finish or not routing.next_member:
            logger.info("Agent '%s': crew supervisor decided to finish", node_name)
            decision_msg = note(f"[Crew round {round_idx}] Finishing — all members have contributed.")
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

        delegation_msg = note(f"[Crew round {round_idx}] Delegating to '{member_name}': {routing.instruction}")
        all_new_messages.append(delegation_msg)
        supervisor_context.append(delegation_msg)

        member_tool_map = _build_member_tool_map(
            member.get("tools", []), tool_map, tool_name_to_skill_id,
        )

        instruction = routing.instruction
        if in_order is not None and results:  # nobody has told this member what the others have done
            unknown = notices(writes_by_outcome(all_new_messages)[1])
            instruction = "\n\n".join([instruction, "This is what the others have done:", told_within(results), *unknown])

        step_msgs, step_status, step_guard = await _run_member_step(
            member=member,
            others=[other for other in members if other["name"] != member_name],
            instruction=instruction,
            base_messages=messages,
            system_prompt=system_prompt,
            llm_with_tools=llm_with_tools,
            llm_followup=llm_followup,
            tool_map=member_tool_map,
            offered=list(tool_map),
            node_name=node_name,
            guard_configs=guard_configs,
            execute_tool_calls_fn=execute_tool_calls_fn,
            has_tool_calls_fn=has_tool_calls_fn,
            adapter=adapter,
            fallbacks=fallbacks,
            GuardApprovalRequired=GuardApprovalRequired,
            tool_name_to_skill_id=tool_name_to_skill_id,
            manuals=manuals,
        )
        all_new_messages.extend(step_msgs)

        if step_guard:
            pending_guard.extend(step_guard)
            status = step_status
            break

        result = result_of(f"[{member_name}]", step_msgs, step_status, pii_guard_config)
        if its_part := result.found(in_app=in_app):
            found.append(f"{result.name} {its_part}")
        if result.failed:
            status = step_status
            break

        results.append(result)
        told = with_notices(result.told(), writes_by_outcome(step_msgs)[1])
        feedback = HumanMessage(content=f"Result from {told}")
        supervisor_context.append(feedback)
    else:
        logger.warning(
            "Agent '%s': crew reached max rounds (%d)", node_name, max_rounds,
        )
        if in_order:
            status = "success:partial"

    if not pending_guard and "failure" not in status and results:
        synth_msgs = await _synthesize_crew(
            messages=messages,
            system_prompt=system_prompt,
            llm=llm,
            member_results=[result.told() for result in results],
            found=found,
            pii_guard_config=pii_guard_config,
            adapter=adapter,
            fallbacks=fallbacks,
            tool_names=list(tool_map),
        )
        all_new_messages.extend(synth_msgs)
    elif not pending_guard and "failure" in status and (told := what_was_found(found, pii_guard_config)):
        all_new_messages.append(AIMessage(content=told))  # the status still says that the team has failed

    return all_new_messages, status, pending_guard


async def _run_member_step(
    *,
    member: dict[str, Any],
    others: list[dict[str, Any]],
    instruction: str,
    base_messages: list[Any],
    system_prompt: str,
    llm_with_tools: Any,
    llm_followup: Any,
    tool_map: dict[str, Any],
    offered: list[str],
    node_name: str,
    guard_configs: dict[str, dict[str, Any]],
    execute_tool_calls_fn: Any,
    has_tool_calls_fn: Any,
    adapter: VendorAdapter,
    fallbacks: list[FallbackModel] | None = None,
    GuardApprovalRequired: type[Exception] | None = None,
    tool_name_to_skill_id: dict[str, str] | None = None,
    manuals: Manuals | None = None,
) -> tuple[list[Any], str, list[dict[str, Any]]]:
    """Execute a single crew member's task via a mini ReAct loop.

    All members share a model, to which the tools named in ``offered`` are bound. Only those in ``tool_map`` run.

    Returns ``(step_messages, status, pending_guard)``.
    """
    async def ask(model: Any, given: list[Any]) -> AIMessage:
        if manuals:
            given = manuals.added_to(given, new_messages, tool_map)
        return made_whole(await invoke_model(
            model, given, adapter=adapter, node_name=node_name, fallbacks=fallbacks, available_tool_names=offered,
        ), given)

    member_name = member["name"]
    member_role = member.get("role", "")

    the_others = "\n".join([
        "The others in your team:",
        *(f"- {quoted(o['name'])}: {' '.join((o.get('role') or '').split())[:_ROLE_CHARS]}" for o in others),
        "Do only what you are told to do here and leave the rest to them, also when you have the tools for it. "
        f"{NO_ORDERS}\n\n",
    ]) if others else ""
    member_system = (
        f"{system_prompt}\n\n"
        f"You are '{member_name}', a team member with the following role:\n{member_role}\n\n{the_others}"
        f"Focus only on the specific instruction given to you. "
        f"Use your available tools to accomplish the task."
    ).lstrip()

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
        response = await ask(effective_llm, step_context)
        response = await extract_and_upload_images(response)
        new_messages.append(response)

        rounds = 0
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
            llm_followup, step_context, new_messages, adapter=adapter, tool_names=offered, node_name=node_name, fallbacks=fallbacks,
        )

    except Exception as e:
        if GuardApprovalRequired and isinstance(e, GuardApprovalRequired):
            new_messages.extend(e.results)
            return new_messages, f"guard_pending:{e.tool_name}", e.waiting

        logger.error(
            "Agent '%s' member '%s' failed: %s",
            node_name, member_name, name_for_logs(e),
        )
        new_messages.append(AIMessage(content=failed_text(e)))
        return new_messages, f"failure:{type(e).__name__}", []

    return new_messages, status, []


async def _synthesize_crew(
    *,
    messages: list[Any],
    system_prompt: str,
    llm: Any,
    member_results: list[str],
    adapter: VendorAdapter,
    tool_names: list[str],
    found: list[str] | None = None,
    fallbacks: list[FallbackModel] | None = None,
    pii_guard_config: dict[str, Any] | None = None,
) -> list[Any]:
    """Combine all member contributions into a final coherent answer. ``found`` is what a person is told when that fails."""
    found = member_results if found is None else found
    results_block = "\n\n".join(member_results)
    synthesis_instruction = HumanMessage(
        content=(
            "All team members have completed their tasks. Here are their results:\n\n"
            f"{results_block}\n\n"
            "Synthesize these results into a single, coherent final answer "
            "to the task you were given. Preserve key details and insights from "
            "each member's contribution."
        ),
    )

    synth_context: list[Any] = []
    if system_prompt:
        synth_context.append(SystemMessage(content=system_prompt))
    synth_context.extend(m for m in messages if not isinstance(m, SystemMessage))
    synth_context.append(synthesis_instruction)

    tell("writing")
    try:
        response = await ask_for_text(llm, synth_context, adapter, tool_names, fallbacks=fallbacks)
        response = or_what_was_found(response, found, pii_guard_config)
        response.content = keep_notice(response.content, member_results)
        return [synthesis_instruction, response]
    except Exception as e:
        logger.error("Crew synthesis failed: %s", name_for_logs(e))
        return [synthesis_instruction, AIMessage(content=not_summed_up(e, found, pii_guard_config))]


