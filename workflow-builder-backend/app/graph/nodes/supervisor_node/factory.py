"""SupervisorNode factory: orchestrates multiple agents via structured routing."""

import asyncio
import random
from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from app.features.observability import activity_manager
from app.features.workflow.llm_provider import build_llm_from_config_row
from app.features.workflow.prompt_builder import build_date_context
from app.features.workflow.soul_context import append_memory_context, append_relevant_company_context
from app.graph.nodes.node_utils import (
    build_base_llm,
    normalize_node_name,
    resolve_fallback_llm_rows,
)
from app.graph.state import (
    WorkflowState,
    get_completed_steps,
    get_plan_version,
    make_active_steps,
    make_completed_steps,
)
from app.utils.llm_compat import detect_vendor, get_normalizer, get_invoke_strategy
from app.utils.llm_compat.transient_errors import is_transient_llm_error
from app.utils.logger import get_logger

from .guards import handle_pending_guard, request_gate_approval
from .planning import backfill_missing_replan_steps, build_routing_schema, normalize_plan_steps, plan_step_to_dict
from .prompt import build_system_prompt
from .state_inspection import build_iteration_status
from .synthesis import build_supervisor_context

logger = get_logger(__name__)

_ROUTING_MAX_RETRIES = 4
_ROUTING_BASE_DELAY = 2.0
_ROUTING_MAX_DELAY = 60.0


async def _build_supervisor_fallback_factories(
    *,
    configured_vendor_name: str,
    configured_model_name: str,
    pii_guard_config: dict[str, Any] | None,
    node_name: str,
    enabled: bool = True,
) -> list[Any] | None:
    """Build ordered supervisor fallback factories.

    Fallback is enabled by default for supervisor nodes.
    """
    if not enabled:
        logger.info(
            "Supervisor '%s': cross-model fallback disabled by configuration",
            node_name,
        )
        return None

    rows = await resolve_fallback_llm_rows(
        exclude_vendor=configured_vendor_name,
        exclude_name=configured_model_name,
        node_name=node_name,
        enabled=True,
    )
    if not rows:
        return None

    factories: list[Any] = []
    for fb_row in rows:
        async def _factory(r: dict[str, Any] = fb_row) -> Any:
            return await build_llm_from_config_row(
                r, pii_guard_config=pii_guard_config,
            )
        factories.append(_factory)
    return factories


async def create_supervisor_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that routes to agents based on LLM decision."""
    llm_config = config.get("llm_config", {})
    prompt_data = config.get("prompt", {})
    agent_list = config.get("agent_list", [])
    agent_manifest = config.get("agent_manifest", [])
    max_iterations = config.get("max_iterations", 10)
    node_name = config.get("node_name", "supervisor")
    graph_name = config.get("graph_name", node_name)
    gate_config: dict[str, Any] | None = config.get("gate_config")
    strategy: str | None = config.get("strategy")
    node_id: str = config.get("_node_id", "")
    workflow_name: str = config.get("_workflow_name", "")
    configured_vendor_name = (
        (((llm_config or {}).get("llm") or {}).get("vendor_name"))
        if isinstance(llm_config, dict)
        else ""
    ) or ""
    configured_model_name = (
        (((llm_config or {}).get("llm") or {}).get("name"))
        if isinstance(llm_config, dict)
        else ""
    ) or ""

    sequential: bool = config.get("sequential", True)
    input_node_names = set(config.get("input_node_names", []))
    clarifier_names = set(config.get("_clarifier_names", []))

    vendor = detect_vendor(llm_config)
    normalizer = get_normalizer(vendor)
    invoker = get_invoke_strategy(vendor)

    pii_guard_config = config.get("pii_guard_config")
    llm = await build_base_llm(llm_config, pii_guard_config=pii_guard_config)

    _fallback_fns = await _build_supervisor_fallback_factories(
        configured_vendor_name=configured_vendor_name,
        configured_model_name=configured_model_name,
        pii_guard_config=pii_guard_config,
        node_name=node_name,
        enabled=bool(config.get("enable_fallback", True)),
    )

    base_system_prompt = build_system_prompt(
        prompt_data,
        agent_list,
        max_iterations,
        agent_manifest,
        strategy=strategy,
        sequential=sequential,
    )
    PlanDecision = build_routing_schema(agent_list)
    structured_llm = llm.with_structured_output(PlanDecision, include_raw=True, method="function_calling")

    async def _log_supervisor_event(
        state: WorkflowState,
        event_type: str,
        *,
        model_name: str = "",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        prompt_tokens_cost: float = 0.0,
        completion_tokens_cost: float = 0.0,
        total_cost: float = 0.0,
    ) -> None:
        context = activity_manager.build_state_context(state)
        await activity_manager.log_event(
            workflow_id=context["workflow_id"],
            workflow_name=context["workflow_name"] or workflow_name,
            thread_id=context["thread_id"],
            source="node",
            event_type=event_type,
            actor_name=node_name,
            node_name=node_name,
            node_type="supervisor",
            model_name=model_name or configured_model_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            prompt_tokens_cost=prompt_tokens_cost,
            completion_tokens_cost=completion_tokens_cost,
            total_cost=total_cost,
        )

    async def supervisor_node(state: WorkflowState) -> dict[str, Any]:
        my_count = state.get("invocations", {}).get(graph_name, 0)

        if state.get("current_turn", 0) == 0 and my_count > 0:
            logger.info(
                "Supervisor '%s': new conversation turn detected — resetting "
                "invocation count from %d to 0",
                node_name, my_count,
            )
            my_count = 0

        guard_result = handle_pending_guard(state, node_name, graph_name, my_count)
        if guard_result is not None:
            await _log_supervisor_event(state, "supervisor_routed")
            return guard_result

        if my_count >= max_iterations:
            logger.warning(
                "Supervisor '%s' reached max iterations (%d) – marking plan complete",
                node_name, max_iterations,
            )
            plan = state.get("plan") or []
            pv = get_plan_version(state) + 1
            return {
                "next_nodes": [],
                "plan": plan,
                "step_index": len(plan),
                "completed_steps": make_completed_steps(pv, list(range(len(plan)))),
                "active_steps": make_active_steps(pv, []),
                "evaluation_status": "",
                "replan_context": "",
                "messages": [AIMessage(
                    content="[Supervisor] Max iterations reached — completing workflow.",
                    additional_kwargs={"agent": node_name},
                )],
                "actions": [f"{node_name}:routed:FINISH(max_iterations)"],
                "invocations": {graph_name: my_count + 1},
                "current_turn": my_count + 1,
            }

        is_replan = state.get("evaluation_status") == "fail"
        replan_context = state.get("replan_context", "")
        guard_feedback = state.get("guard_rejection_feedback", "")
        existing_plan = state.get("plan") or []
        current_step_index = state.get("step_index", 0)
        completed_step_indices = get_completed_steps(state)
        current_plan_version = get_plan_version(state)

        messages = build_supervisor_context(state)
        messages = normalizer.normalize_all_messages(messages)
        system_prompt = append_relevant_company_context(
            base_system_prompt,
            state.get("soul_summary"),
        )
        system_prompt = append_memory_context(
            system_prompt,
            state.get("memory_context"),
        )
        date_ctx = build_date_context(
            include_tavily_time_sensitive_guidance=False,
        )
        system_prompt = (
            f"{system_prompt}\n\n{date_ctx}" if system_prompt else date_ctx
        )
        if system_prompt:
            messages = [SystemMessage(content=system_prompt)] + messages

        from app.utils.llm_compat.context_manager import manage_context
        messages = await manage_context(messages, llm)

        await _log_supervisor_event(state, "node_started")
        await _log_supervisor_event(state, "llm_request")

        if is_replan and (replan_context or guard_feedback):
            done_steps = [
                plan_step_to_dict(existing_plan[i])
                for i in sorted(completed_step_indices)
                if i < len(existing_plan)
            ] if existing_plan else []
            completed_step_numbers = {
                s.get("step_number", i + 1) for i, s in enumerate(done_steps)
            }
            completed_lines = "\n".join(
                f"  Step {s.get('step_number', i+1)}. {s.get('agent_name', '?')}: {s.get('task', '?')}"
                for i, s in enumerate(done_steps)
            ) or "  (none)"
            remaining = [
                plan_step_to_dict(existing_plan[i])
                for i in range(len(existing_plan))
                if i not in completed_step_indices
            ] if existing_plan else []
            remaining_lines = "\n".join(
                f"  Step {s.get('step_number', i+1)}. {s.get('agent_name', '?')}: {s.get('task', '?')}"
                for i, s in enumerate(remaining)
            ) or "  (none)"
            replan_msg = (
                f"[REPLAN REQUIRED] The evaluator rejected step(s)."
                f"\n{replan_context}\n"
            )
            if guard_feedback:
                replan_msg += (
                    f"[REVIEWER FEEDBACK] A human reviewer rejected the proposed action "
                    f"and provided the following feedback that MUST be incorporated "
                    f"into the revised plan:\n{guard_feedback}\n\n"
                )
            completed_step_nums_str = (
                ", ".join(str(n) for n in sorted(completed_step_numbers))
                if completed_step_numbers else "(none)"
            )
            replan_msg += (
                f"Already completed steps (DO NOT repeat these step numbers):\n"
                f"{completed_lines}\n"
                f"COMPLETED STEP NUMBERS: {completed_step_nums_str}\n\n"
                f"Remaining plan steps that MUST ALL be included in your revised plan:\n"
                f"{remaining_lines}\n\n"
                f"CRITICAL: Produce a revised plan that covers ALL remaining steps listed "
                f"above — not just the failed step. You MUST include every step that has "
                f"not been completed yet, including downstream steps like image creation, "
                f"email sending, or any other step that depends on the retried step. "
                f"If you omit downstream steps, they will be permanently skipped and the "
                f"workflow will be incomplete.\n"
                f"Do NOT re-create steps whose step numbers are already completed "
                f"({completed_step_nums_str}). "
                f"Note: the same agent may appear in multiple steps — only skip the "
                f"specific step numbers listed above, NOT all steps using that agent. "
                f"Their outputs are preserved and available to downstream steps.\n"
                f"You MUST produce a plan. Do NOT ask clarification questions during replan."
            )
            messages.append(HumanMessage(content=replan_msg))
        elif my_count > 0:
            status_msg = build_iteration_status(my_count, max_iterations, state)
            messages.append(HumanMessage(content=status_msg))

        decision: BaseModel | None = None
        decision_raw_msg: AIMessage | None = None
        _routing_failed = False
        _routing_error: Exception | None = None

        _transient_failures = 0
        _parse_failures = 0
        _active_structured_llm = structured_llm
        _fallback_idx = -1
        while True:
            try:
                structured_result = await _active_structured_llm.ainvoke(messages)
                decision = structured_result["parsed"]
                decision_raw_msg = structured_result.get("raw")
                break
            except Exception as e:
                if is_transient_llm_error(e):
                    _transient_failures += 1
                    if _transient_failures >= _ROUTING_MAX_RETRIES:
                        if _fallback_fns:
                            _fallback_idx += 1
                            if _fallback_idx < len(_fallback_fns):
                                _tier = ("secondary", "tertiary")[_fallback_idx] if _fallback_idx < 2 else f"fallback-{_fallback_idx}"
                                try:
                                    fb_llm = await _fallback_fns[_fallback_idx]()
                                    _active_structured_llm = fb_llm.with_structured_output(
                                        PlanDecision, include_raw=True, method="function_calling",
                                    )
                                    _transient_failures = 0
                                    logger.info(
                                        "Supervisor '%s': falling back to %s LLM for planning",
                                        node_name, _tier,
                                    )
                                    continue
                                except Exception as fb_exc:
                                    logger.warning(
                                        "Supervisor '%s': failed to build %s fallback LLM: %s",
                                        node_name, _tier, fb_exc,
                                    )

                        logger.error(
                            "Supervisor '%s' planning transient error persisted after %d attempts: %s",
                            node_name, _transient_failures, e,
                        )
                        _routing_error = e
                        _routing_failed = True
                        usage = await activity_manager.extract_usage_details(
                            e if hasattr(e, "usage_metadata") or hasattr(e, "response_metadata") else None,
                            configured_vendor_name,
                            configured_model_name,
                            fallback_vendor_name=vendor,
                        )
                        await _log_supervisor_event(
                            state,
                            "llm_response",
                            model_name=usage["model_name"],
                            prompt_tokens=usage["prompt_tokens"],
                            completion_tokens=usage["completion_tokens"],
                            total_tokens=usage["total_tokens"],
                            prompt_tokens_cost=usage["prompt_tokens_cost"],
                            completion_tokens_cost=usage["completion_tokens_cost"],
                            total_cost=usage["total_cost"],
                        )
                        break
                    delay = min(
                        _ROUTING_BASE_DELAY * (2 ** (_transient_failures - 1)),
                        _ROUTING_MAX_DELAY,
                    )
                    jitter = random.uniform(0, delay * 0.25)
                    wait = delay + jitter
                    logger.warning(
                        "Supervisor '%s' planning transient error (attempt %d/%d), retrying in %.1fs: %s",
                        node_name, _transient_failures, _ROUTING_MAX_RETRIES, wait, e,
                    )
                    await asyncio.sleep(wait)
                    continue

                _routing_error = e
                _parse_failures += 1
                if _parse_failures < 2:
                    logger.warning(
                        "Supervisor '%s' planning failed (attempt %d), retrying: %s",
                        node_name, _parse_failures, e,
                    )
                    continue

                if _fallback_fns:
                    _fallback_idx += 1
                    if _fallback_idx < len(_fallback_fns):
                        _tier = ("secondary", "tertiary")[_fallback_idx] if _fallback_idx < 2 else f"fallback-{_fallback_idx}"
                        try:
                            fb_llm = await _fallback_fns[_fallback_idx]()
                            _active_structured_llm = fb_llm.with_structured_output(
                                PlanDecision, include_raw=True, method="function_calling",
                            )
                            _parse_failures = 0
                            logger.info(
                                "Supervisor '%s': falling back to %s LLM for planning after non-transient error: %s",
                                node_name, _tier, e,
                            )
                            continue
                        except Exception as fb_exc:
                            logger.warning(
                                "Supervisor '%s': failed to build %s fallback LLM: %s",
                                node_name, _tier, fb_exc,
                            )

                logger.error(
                    "Supervisor '%s' planning failed after retry: %s",
                    node_name, e,
                )
                _routing_failed = True
                usage = await activity_manager.extract_usage_details(
                    e if hasattr(e, "usage_metadata") or hasattr(e, "response_metadata") else None,
                    configured_vendor_name,
                    configured_model_name,
                    fallback_vendor_name=vendor,
                )
                await _log_supervisor_event(
                    state,
                    "llm_response",
                    model_name=usage["model_name"],
                    prompt_tokens=usage["prompt_tokens"],
                    completion_tokens=usage["completion_tokens"],
                    total_tokens=usage["total_tokens"],
                    prompt_tokens_cost=usage["prompt_tokens_cost"],
                    completion_tokens_cost=usage["completion_tokens_cost"],
                    total_cost=usage["total_cost"],
                )

        if _routing_failed:
            error_reason = str(_routing_error)[:200]
            await _log_supervisor_event(state, "supervisor_routed")
            return {
                "next_nodes": [],
                "messages": [AIMessage(
                    content=(
                        f"The orchestrator encountered an internal error and could not "
                        f"create a plan. Reason: {error_reason}"
                    ),
                    additional_kwargs={"agent": node_name},
                )],
                "actions": [f"{node_name}:failure:planning_error"],
                "invocations": {graph_name: my_count + 1},
                "current_turn": my_count + 1,
            }

        name_lookup = {normalize_node_name(a): a for a in agent_list}

        if is_replan and decision is not None and not decision.plan and getattr(decision, "clarification_question", ""):
            logger.warning(
                "Supervisor '%s': replan produced a clarification question "
                "instead of a revised plan — suppressing clarification and "
                "retrying the failed step(s). Question was: '%s'",
                node_name, decision.clarification_question[:200],
            )
            failed_steps = [
                plan_step_to_dict(existing_plan[i])
                for i in range(len(existing_plan))
                if i not in completed_step_indices
            ] if existing_plan else []
            for i, s in enumerate(failed_steps):
                s["step_number"] = len(list(completed_step_indices)) + i + 1
            full_plan = [
                existing_plan[i]
                for i in sorted(completed_step_indices)
                if i < len(existing_plan)
            ] + failed_steps
            for i, s in enumerate(full_plan):
                s["step_number"] = i + 1
            new_completed = list(range(len(full_plan) - len(failed_steps)))
            new_step_index = len(new_completed)
            plan_summary = "\n".join(
                f"  {s.get('step_number', i+1)}. {s.get('agent_name', '?')}: "
                f"{s.get('task', '?')}"
                for i, s in enumerate(full_plan)
            )
            new_plan_version = current_plan_version + 1
            result = {
                "plan": full_plan,
                "step_index": new_step_index,
                "completed_steps": make_completed_steps(new_plan_version, new_completed),
                "active_steps": make_active_steps(new_plan_version, []),
                "evaluation_status": "",
                "replan_context": "",
                "guard_rejection_feedback": "",
                "next_nodes": [],
                "actions": [f"{node_name}:planned:{len(full_plan)}_steps(replan_forced)"],
                "invocations": {graph_name: my_count + 1},
                "current_turn": my_count + 1,
                "messages": [AIMessage(
                    content=f"[Plan — retry]\n{plan_summary}",
                    additional_kwargs={"agent": node_name},
                )],
            }
        elif decision is not None and decision.plan:
            plan_steps = normalize_plan_steps(decision.plan, name_lookup)

            if is_replan:
                completed = [
                    existing_plan[i]
                    for i in sorted(completed_step_indices)
                    if i < len(existing_plan)
                ]
                completed_step_nums = {
                    s.get("step_number", 0) for s in completed
                }
                original_count = len(plan_steps)
                plan_steps = [
                    s for s in plan_steps
                    if s.get("step_number", 0) not in completed_step_nums
                ]
                if len(plan_steps) < original_count:
                    logger.info(
                        "Supervisor '%s': stripped %d already-completed "
                        "step(s) from replan (step numbers: %s)",
                        node_name,
                        original_count - len(plan_steps),
                        ", ".join(str(n) for n in sorted(completed_step_nums)),
                    )
                plan_steps = backfill_missing_replan_steps(
                    plan_steps,
                    existing_plan,
                    completed_step_indices,
                    node_name=node_name,
                )
                full_plan = completed + plan_steps
                for i, s in enumerate(full_plan):
                    s["step_number"] = i + 1
                new_completed = list(range(len(completed)))
                new_step_index = len(completed)
                logger.info(
                    "Supervisor '%s': replanned — kept %d completed steps, "
                    "added %d new steps, resuming at step %d",
                    node_name, len(completed), len(plan_steps), new_step_index,
                )
            else:
                full_plan = plan_steps
                new_step_index = 0
                new_completed = []
                logger.info(
                    "Supervisor '%s': created plan with %d steps",
                    node_name, len(plan_steps),
                )

            plan_summary = "\n".join(
                f"  {s.get('step_number', i+1)}. {s.get('agent_name', '?')}: "
                f"{s.get('task', '?')}"
                f"{' (depends_on: ' + str(s.get('depends_on', [])) + ')' if s.get('depends_on') else ''}"
                for i, s in enumerate(full_plan)
            )

            new_plan_version = (
                current_plan_version + 1 if is_replan else max(current_plan_version, 1)
            )
            result: dict[str, Any] = {
                "plan": full_plan,
                "step_index": new_step_index,
                "completed_steps": make_completed_steps(new_plan_version, new_completed),
                "active_steps": make_active_steps(new_plan_version, []),
                "evaluation_status": "",
                "replan_context": "",
                "guard_rejection_feedback": "",
                "next_nodes": [],
                "actions": [f"{node_name}:planned:{len(full_plan)}_steps"],
                "invocations": {graph_name: my_count + 1},
                "current_turn": my_count + 1,
                "messages": [AIMessage(
                    content=f"[Plan]\n{plan_summary}",
                    additional_kwargs={"agent": node_name},
                )],
            }

            if decision.clarification_question:
                result["messages"] = [AIMessage(
                    content=decision.clarification_question,
                    additional_kwargs={"agent": node_name, "node_type": "clarification"},
                )]
                result["actions"].append(f"{node_name}:needs_clarification")

        else:
            has_clarification = (
                decision is not None
                and getattr(decision, "clarification_question", "")
            )
            if has_clarification:
                logger.info(
                    "Supervisor '%s': needs clarification — '%s'",
                    node_name, decision.clarification_question[:120],
                )
                clarifier_target = (
                    next(iter(clarifier_names), None)
                    or next(iter(input_node_names), None)
                )
                result = {
                    "plan": existing_plan or [],
                    "step_index": len(existing_plan) if existing_plan else 0,
                    "evaluation_status": "clarification",
                    "replan_context": "",
                    "next_nodes": [clarifier_target] if clarifier_target else [],
                    "actions": [f"{node_name}:needs_clarification"],
                    "invocations": {graph_name: my_count + 1},
                    "current_turn": my_count + 1,
                    "messages": [AIMessage(
                        content=decision.clarification_question,
                        additional_kwargs={"agent": node_name, "node_type": "clarification"},
                    )],
                }
            else:
                logger.warning(
                    "Supervisor '%s': LLM returned empty plan — forwarding to finish",
                    node_name,
                )
                result = {
                    "plan": existing_plan or [],
                    "step_index": len(existing_plan) if existing_plan else 0,
                    "evaluation_status": "",
                    "replan_context": "",
                    "next_nodes": [],
                    "actions": [f"{node_name}:planned:0_steps"],
                    "invocations": {graph_name: my_count + 1},
                    "current_turn": my_count + 1,
                }

        usage = await activity_manager.extract_usage_details(
            decision_raw_msg,
            configured_vendor_name,
            configured_model_name,
            fallback_vendor_name=vendor,
        )
        await _log_supervisor_event(
            state,
            "llm_response",
            model_name=usage["model_name"],
            prompt_tokens=usage["prompt_tokens"],
            completion_tokens=usage["completion_tokens"],
            total_tokens=usage["total_tokens"],
            prompt_tokens_cost=usage["prompt_tokens_cost"],
            completion_tokens_cost=usage["completion_tokens_cost"],
            total_cost=usage["total_cost"],
        )
        await _log_supervisor_event(state, "supervisor_routed")

        return result

    return supervisor_node
