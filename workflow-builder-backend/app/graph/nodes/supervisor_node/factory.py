"""SupervisorNode factory: orchestrates multiple agents via structured routing."""

import asyncio
import random
from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from app.features.observability import activity_manager
from app.features.settings import settings_manager
from app.features.workflow.agent_text import CLOSING, NOT_PLANNED, failed_text, limit_note, note
from app.features.workflow.llm_provider import build_llm_from_config_row, resolve_llm_config
from app.features.workflow.prompt_builder import build_date_context
from app.features.workflow.soul_context import append_memory_context, append_relevant_company_context
from app.graph.nodes.node_utils import (
    build_base_llm,
    normalize_node_name,
    resolve_fallback_llm_rows,
    task_of,
)
from app.graph.state import (
    WorkflowState,
    get_completed_steps,
    get_plan_version,
    make_active_steps,
    make_completed_steps,
)
from app.models.prompt import prompt_of
from app.utils.llm_compat import detect_vendor, get_normalizer, get_invoke_strategy
from app.utils.llm_compat.transient_errors import is_transient_llm_error
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs

from .planning import (
    NO_STEPS,
    ask_about_new_work,
    build_routing_schema,
    details,
    last_answer,
    normalize_plan_steps,
    plan_step_to_dict,
    revised_plan,
    why_unusable,
)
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
    llm_config = await resolve_llm_config(config.get("llm_config", {}))
    prompt_data = prompt_of(config)
    agent_list = config.get("agent_list", [])
    agent_manifest = config.get("agent_manifest", [])
    max_iterations = config.get("max_iterations", 10)
    node_name = config.get("node_name", "supervisor")
    graph_name = config.get("graph_name", node_name)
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

    # Without a model of its own the supervisor uses the one of the settings, see ``build_base_llm``.
    vendor = detect_vendor(llm_config or await settings_manager.get_system_llm_config("primary"))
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

    def _finish(state: WorkflowState, my_count: int, message: AIMessage, action: str) -> dict[str, Any]:
        """End the run here. Only the steps that are done stay in the plan, so that nobody comes back to the supervisor."""
        done = get_completed_steps(state)
        plan = [step for i, step in enumerate(state.get("plan") or []) if i in done]
        left = [step for i, step in enumerate(state.get("plan") or []) if i not in done]
        pv = get_plan_version(state) + 1
        return {
            "next_nodes": [],
            "plan": plan,
            "not_carried_out": [task_of(step) for step in left],
            "step_index": len(plan),
            "completed_steps": make_completed_steps(pv, list(range(len(plan)))),
            "active_steps": make_active_steps(pv, []),
            "evaluation_status": "",
            "replan_context": "",
            "messages": [message],
            "actions": [f"{node_name}:{action}"],
            "invocations": {graph_name: my_count + 1},
            "current_turn": my_count + 1,
        }

    async def supervisor_node(state: WorkflowState) -> dict[str, Any]:
        my_count = state.get("invocations", {}).get(graph_name, 0)  # of this request

        if my_count >= max_iterations:
            logger.warning(
                "Supervisor '%s' reached max iterations (%d) – marking plan complete",
                node_name, max_iterations,
            )
            return _finish(
                state, my_count,
                limit_note("[Supervisor] Max iterations reached — completing workflow.", agent=node_name),
                "routed:FINISH(max_iterations)",
            )

        is_replan = state.get("evaluation_status") == "fail"
        replan_context = state.get("replan_context", "")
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
        date_ctx = build_date_context()
        system_prompt = (
            f"{system_prompt}\n\n{date_ctx}" if system_prompt else date_ctx
        )
        if system_prompt:
            messages = [SystemMessage(content=system_prompt)] + messages

        from app.utils.llm_compat.context_manager import manage_context
        messages = await manage_context(messages, llm)

        await _log_supervisor_event(state, "node_started")
        await _log_supervisor_event(state, "llm_request")

        if is_replan and replan_context:
            def lines(done: bool) -> str:
                return "\n".join(
                    f"  Step {i + 1}{' [REJECTED]' if s.get('rejection') and not done else ''}. "
                    f"{s.get('agent_name', '?')}: {s.get('task', '?')}"
                    f"{' (depends_on: ' + str(s['depends_on']) + ')' if s.get('depends_on') else ''}"
                    f"{'' if done else details(s)}"
                    for i, s in enumerate(existing_plan) if (i in completed_step_indices) is done
                ) or "  (none)"

            open_numbers = ", ".join(str(i + 1) for i in range(len(existing_plan)) if i not in completed_step_indices)
            replan_msg = (
                f"[REPLAN REQUIRED] The evaluator rejected step(s)."
                f"\n{replan_context}\n"
                f"Completed steps (never list them again, also not in other words; their outputs are "
                f"preserved and available to the steps that depend on them):\n"
                f"{lines(True)}\n\n"
                f"Open steps:\n"
                f"{lines(False)}\n\n"
                f"Produce a plan for ALL open steps, not just the rejected one. For each step of your plan, "
                f"put into \"replaces\" the numbers of the open steps it stands for:\n"
                f"  - an open step that you keep, reword, move or renumber: its number above, e.g. [2]\n"
                f"  - open steps that you merge into one: all their numbers, e.g. [2, 3]\n"
                f"  - an open step that you split into several: the same number on each of them\n"
                f"  - a step that is new work: []\n"
                f"Each of these numbers must be in \"replaces\" of at least one step: {open_numbers}. "
                f"No other number may be. Otherwise the plan cannot be used.\n"
                f"For an open step that you keep, also copy its data, expected_output and input_mode, where it has them.\n"
                f"You MUST produce a plan. Do NOT ask clarification questions during replan."
            )
            messages.append(HumanMessage(content=replan_msg))
        elif my_count > 0:
            status_msg = build_iteration_status(my_count, max_iterations, state)
            messages.append(HumanMessage(content=status_msg))

        decision: BaseModel | None = None
        decision_raw_msg: AIMessage | None = None
        _routing_error: Exception | None = None

        _transient_failures = 0
        _parse_failures = 0
        _asked_again = False  # a new plan is asked about once, whatever the reason
        keep_open = False
        _active_structured_llm = structured_llm
        _fallback_idx = -1
        while True:
            try:
                structured_result = await _active_structured_llm.ainvoke(messages)
                decision = structured_result["parsed"]
                decision_raw_msg = structured_result.get("raw")
                if is_replan:
                    known = (decision.plan if decision else [], existing_plan, completed_step_indices)
                    problem = why_unusable(*known)
                    doubt = ask_about_new_work(*known)
                    if (problem or doubt) and not _asked_again:
                        _asked_again = True
                        logger.warning("Supervisor '%s': the new plan is not clear, asking once more", node_name)
                        refused = f"Your last answer cannot be used. {problem}\n" if problem else ""
                        messages = [*messages, HumanMessage(content=(
                            f"[REPLAN REQUIRED] {refused}{doubt}{last_answer(structured_result)}"
                            f"Give the whole plan for the open steps again."
                        ))]
                        continue
                    keep_open = bool(problem)  # no part of it is used: what it leaves out or repeats is not known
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
                                        node_name, _tier, type(fb_exc).__name__,
                                    )

                        logger.error(
                            "Supervisor '%s' planning transient error persisted after %d attempts: %s",
                            node_name, _transient_failures, name_for_logs(e),
                        )
                        _routing_error = e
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
                        node_name, _transient_failures, _ROUTING_MAX_RETRIES, wait, type(e).__name__,
                    )
                    await asyncio.sleep(wait)
                    continue

                _parse_failures += 1
                if _parse_failures < 2:
                    logger.warning(
                        "Supervisor '%s' planning failed (attempt %d), retrying: %s",
                        node_name, _parse_failures, type(e).__name__,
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
                                node_name, _tier, type(e).__name__,
                            )
                            continue
                        except Exception as fb_exc:
                            logger.warning(
                                "Supervisor '%s': failed to build %s fallback LLM: %s",
                                node_name, _tier, type(fb_exc).__name__,
                            )

                logger.error(
                    "Supervisor '%s' planning failed after retry: %s",
                    node_name, name_for_logs(e),
                )
                _routing_error = e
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

        keep_open = keep_open or (_routing_error is not None and _asked_again)
        if _routing_error and not keep_open:
            await _log_supervisor_event(state, "supervisor_routed")
            return _finish(
                state, my_count,
                AIMessage(
                    content=failed_text(_routing_error, NOT_PLANNED),
                    additional_kwargs={"agent": node_name, "node_type": CLOSING},
                ),
                "failure:planning_error",
            )

        name_lookup = {normalize_node_name(a): a for a in agent_list}

        if keep_open:
            full_plan = [plan_step_to_dict(s) for s in existing_plan]
            new_completed = [i for i in range(len(full_plan)) if i in completed_step_indices]
            new_step_index = next((i for i in range(len(full_plan)) if i not in completed_step_indices), len(full_plan))
            logger.warning(
                "Supervisor '%s': no usable plan after asking once more, %d open step(s) stay as they were",
                node_name, len(full_plan) - len(new_completed),
            )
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
                "next_nodes": [],
                "actions": [f"{node_name}:planned:{len(full_plan)}_steps(replan_forced)"],
                "invocations": {graph_name: my_count + 1},
                "current_turn": my_count + 1,
                "messages": [note(f"[Plan]\n{plan_summary}", agent=node_name)],
            }
        elif decision is not None and decision.plan:
            if is_replan:
                full_plan, new_step_index = revised_plan(
                    decision.plan, existing_plan, completed_step_indices, name_lookup,
                )
                new_completed = list(range(new_step_index))
                logger.info(
                    "Supervisor '%s': replanned — kept %d completed steps, %d to do",
                    node_name, new_step_index, len(full_plan) - new_step_index,
                )
            else:
                full_plan = normalize_plan_steps(decision.plan, name_lookup)
                new_step_index = 0
                new_completed = []
                logger.info(
                    "Supervisor '%s': created plan with %d steps",
                    node_name, len(full_plan),
                )

            plan_summary = "\n".join(
                f"  {s.get('step_number', i+1)}. {s.get('agent_name', '?')}: "
                f"{s.get('task', '?')}"
                f"{' (depends_on: ' + str(s.get('depends_on', [])) + ')' if s.get('depends_on') else ''}"
                for i, s in enumerate(full_plan)
            )

            # Always a new version: the steps done under an older one, which the
            # conversation's last request may have left, are not steps of this plan.
            new_plan_version = current_plan_version + 1
            result: dict[str, Any] = {
                "plan": full_plan,
                "step_index": new_step_index,
                "completed_steps": make_completed_steps(new_plan_version, new_completed),
                "active_steps": make_active_steps(new_plan_version, []),
                "evaluation_status": "",
                "replan_context": "",
                "next_nodes": [],
                "actions": [f"{node_name}:planned:{len(full_plan)}_steps"],
                "invocations": {graph_name: my_count + 1},
                "current_turn": my_count + 1,
                "messages": [note(f"[Plan]\n{plan_summary}", agent=node_name)],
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
                    "Supervisor '%s': needs clarification",
                    node_name,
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
                    "actions": [f"{node_name}:{NO_STEPS}"],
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
