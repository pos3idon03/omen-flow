"""RouterNode: logical branching based on data using rules, semantics, classifiers, or plan state."""

from typing import Any, Callable

from langchain_core.messages import AIMessage

from typesafe_sdk import Choice

from app.features.decisions.decision_service import decide
from app.features.settings.settings_manager import get_decision_confidence_threshold
from app.graph.nodes.agent_node.schema_utils import format_generated_files_as_data
from app.graph.nodes.node_utils import handoff_of, normalize_node_name as _normalize_node_name
from app.graph.nodes.supervisor_node.planning import _resolve_input_mode
from app.graph.state import WorkflowState, get_completed_steps, get_plan_version, make_active_steps
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def create_router_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that evaluates routing conditions.

    Supports four modes via ``router_type``:
      - ``"rule"``       – keyword matching against the last message
      - ``"semantic"``   – LLM-based intent classification
      - ``"classifier"`` – alias for semantic
      - ``"plan"``       – plan-and-execute routing based on supervisor plan state
      - ``"decision"``   – a decision model chooses among the connected steps (``app/features/decisions``)
    """
    node_name = config.get("node_name", "router")
    graph_name = config.get("graph_name", node_name)
    router_type = config.get("router_type", "rule")

    if router_type == "plan":
        return _build_plan_router(config, node_name, graph_name)
    if router_type == "decision":
        return _build_decision_router(config, node_name)

    async def router_node(state: WorkflowState) -> dict[str, Any]:
        messages = state.get("messages", [])
        last_content = _get_last_message_content(messages)

        if router_type == "rule":
            result = _check_output_rule(last_content, config)
        elif router_type == "semantic":
            result = await _check_output_semantic(last_content, config)
        elif router_type == "classifier":
            result = await _check_output_classifier(last_content, config)
        else:
            result = {"route": "default", "reason": "Unknown router type"}

        next_nodes = [result.get("route", "default")]
        logger.info("Router '%s' decided: %s", node_name, next_nodes)

        return {
            "next_nodes": next_nodes,
            "actions": [f"{node_name}:routed:{result.get('route', 'default')}"],
        }

    return router_node


def _build_decision_router(config: dict[str, Any], node_name: str) -> Callable:
    """Ask the decision models which connected step comes next.

    The compiler gives ``decision_targets`` (graph name and description of each step) and resolves
    ``low_confidence_route``. An answer below the threshold (``decision_threshold`` of the node, or
    else of the settings), or none at all, takes that route, or else the first step.
    """
    targets: list[dict[str, str]] = config["decision_targets"]
    names = {target["name"] for target in targets}
    fallback = config.get("low_confidence_route") or targets[0]["name"]
    questions = {"route": Choice(
        instructions=config.get("decision_instructions") or "Which step should handle this message next?",
        criteria={target["name"]: target["description"] or None for target in targets},
    )}

    async def decision_router_node(state: WorkflowState) -> dict[str, Any]:
        route, why = fallback, "no message"
        content = _get_last_message_content(state.get("messages", []))
        if content:
            try:
                answer = (await decide(content, questions, pii_guard_config=config.get("pii_guard_config"))).answers["route"]
                threshold = config.get("decision_threshold")
                threshold = await get_decision_confidence_threshold() if threshold is None else float(threshold)
                sure = answer.choice in names and answer.confidence >= threshold
                route = answer.choice if sure else fallback
                why = f"{answer.choice} at {answer.confidence:.2f}, threshold {threshold:.2f}"
            except WorkflowBuilderError as exc:
                why = exc.message
        logger.info("Decision router '%s' took '%s' (%s)", node_name, route, why)
        return {"next_nodes": [route], "actions": [f"{node_name}:routed:{route}"]}

    return decision_router_node


def _build_plan_router(
    config: dict[str, Any],
    node_name: str,
    graph_name: str,
) -> Callable:
    """Build the plan-mode router callable with dependency-aware dispatch.

    Reads the supervisor's plan from state and dispatches, for each agent,
    the first step whose ``depends_on`` prerequisites are satisfied.  Steps of
    different agents are dispatched in parallel via ``next_nodes``.  Routes back to the
    supervisor on evaluation failure, or forwards to the final-response
    node when all steps are done.

    Required config keys (injected by the compiler):
      - ``agent_names``          – set/list of graph-safe agent names
      - ``final_response_name``  – name of the final-response node
      - ``supervisor_name``      – name of the supervisor for replan routing
      - ``clarifier_name``       – name of the auto-injected _clarifier node
    """
    agent_names: set[str] = set(config.get("agent_names", []))
    final_response_name: str = config.get("final_response_name", "_final_response")
    supervisor_name: str = config.get("supervisor_name", "")
    clarifier_name: str = config.get("clarifier_name", "_clarifier")
    agent_template_map: dict[str, list[dict[str, str]]] = config.get("agent_template_map") or {}

    name_lookup = {_normalize_node_name(n): n for n in agent_names}

    async def plan_router_node(state: WorkflowState) -> dict[str, Any]:
        plan = state.get("plan") or []
        eval_status = state.get("evaluation_status", "")

        if eval_status == "clarification":
            logger.info(
                "PlanRouter '%s': supervisor needs clarification — routing to '%s'",
                node_name, clarifier_name,
            )
            return {
                "next_nodes": [clarifier_name],
                "actions": [f"{node_name}:clarification"],
                "invocations": {graph_name: 1},
            }

        if eval_status == "fail":
            logger.info(
                "PlanRouter '%s': evaluation failed — routing back to supervisor for replan",
                node_name,
            )
            return {
                "next_nodes": [supervisor_name] if supervisor_name else [],
                "actions": [f"{node_name}:replan"],
                "invocations": {graph_name: 1},
            }

        completed = get_completed_steps(state)
        plan_version = get_plan_version(state)

        if not plan:
            logger.info(
                "PlanRouter '%s': empty plan — routing to final response",
                node_name,
            )
            return {
                "next_nodes": [final_response_name],
                "actions": [f"{node_name}:all_steps_done"],
                "invocations": {graph_name: 1},
            }

        ready_steps = _find_ready_steps(plan, completed, name_lookup, agent_names)

        if not ready_steps:
            all_indices = {i for i in range(len(plan))}
            if completed >= all_indices:
                logger.info(
                    "PlanRouter '%s': all %d steps done — routing to final response",
                    node_name, len(plan),
                )
                return {
                    "next_nodes": [final_response_name],
                    "actions": [f"{node_name}:all_steps_done"],
                    "invocations": {graph_name: 1},
                }

            logger.warning(
                "PlanRouter '%s': no ready steps but %d/%d incomplete — "
                "possible dependency deadlock, routing to final response",
                node_name, len(all_indices - completed), len(plan),
            )
            return {
                "next_nodes": [final_response_name],
                "actions": [f"{node_name}:deadlock_fallback"],
                "invocations": {graph_name: 1},
            }

        dispatch_agents: list[str] = []
        dispatch_indices: list[int] = []
        instructions: dict[str, str] = {}
        agent_data_map: dict[str, dict[str, str]] = {}
        include_src_map: dict[str, bool] = {}
        input_mode_map: dict[str, str] = {}

        generated_files = state.get("generated_files") or []
        all_feedback = state.get("agent_feedback") or {}

        for step_idx, step, resolved_agent in ready_steps:
            dispatch_agents.append(resolved_agent)
            dispatch_indices.append(step_idx)

            task = step.get("task", "")
            expected_output = step.get("expected_output", "")
            step_data = step.get("data", {}) or {}
            mode = _resolve_input_mode(step)

            deps = step.get("depends_on") or []
            if deps and generated_files:
                file_data = _collect_file_data_for_agent(generated_files, deps, plan)
                if file_data:
                    if isinstance(step_data, dict):
                        step_data = {**step_data, **file_data}
                    else:
                        step_data = file_data

            dep_context = ""
            if deps:
                dep_context = _collect_dependency_outputs(
                    deps, plan, all_feedback, name_lookup,
                )

            # Always written, also when empty: the maps still hold what the agent got for its last step.
            instruction_text = ""
            if task:
                if dep_context:
                    instruction_text = (
                        f"## Previous Step Results\n{dep_context}\n\n"
                        "Use the above results to inform your work.\n\n"
                    )
                instruction_text += task
                if expected_output:
                    instruction_text += f"\n\nExpected output: {expected_output}"
                if step_data and isinstance(step_data, dict):
                    data_lines = "\n".join(f"  {k}: {v}" for k, v in step_data.items())
                    instruction_text += f"\n\nProvided data:\n{data_lines}"
                if step.get("rejection"):
                    instruction_text += f"\n\nYour last result for this step was not accepted: {step['rejection']}"

                agent_templates = agent_template_map.get(resolved_agent, [])
                if agent_templates:
                    tmpl_names = ", ".join(
                        t["name"] if isinstance(t, dict) else t
                        for t in agent_templates
                    )
                    file_types = {
                        (t.get("file_type", "") if isinstance(t, dict) else "")
                        for t in agent_templates
                    }
                    file_types.discard("")

                    if file_types and file_types <= {"pptx"}:
                        instruction_text += (
                            f"\n\n[Template Reminder] You have assigned presentation "
                            f"template(s): {tmpl_names}. You MUST use your assigned "
                            f"template(s) — do NOT create presentations from scratch. "
                            f"Use `powerpoint_inspect_presentation` to examine the "
                            f"template file, then edit it in place with powerpoint_* "
                            f"tools. Do NOT use `powerpoint_design_presentation`, `powerpoint_create_presentation` or "
                            f"`powerpoint_create_deck_from_outline`."
                        )
                    elif file_types and file_types <= {"docx", "odt"}:
                        instruction_text += (
                            f"\n\n[Template Reminder] You have assigned document "
                            f"template(s): {tmpl_names}. You MUST use your assigned "
                            f"template(s) — do NOT create documents from scratch. "
                            f"Use word_create_document_from_template or edit the "
                            f"template file directly. Do NOT use `word_design_document`."
                        )
                    else:
                        instruction_text += (
                            f"\n\n[Template Reminder] You have assigned document "
                            f"template(s): {tmpl_names}. You MUST use your assigned "
                            f"template(s) — do NOT create documents from scratch. "
                            f"Inspect and edit each template file directly using the "
                            f"appropriate toolkit for its file type, not with a "
                            f"tool that designs a new file."
                        )

            instructions[resolved_agent] = instruction_text
            agent_data_map[resolved_agent] = step_data if isinstance(step_data, dict) else {}

            input_mode_map[resolved_agent] = mode
            include_src_map[resolved_agent] = mode != "prompt_only" and mode != "scoped"

        step_label = ", ".join(str(i + 1) for i in dispatch_indices)
        agent_label = ", ".join(dispatch_agents)
        logger.info(
            "PlanRouter '%s': dispatching step(s) [%s] to agent(s) [%s] (%d parallel)",
            node_name, step_label, agent_label, len(dispatch_agents),
        )

        return {
            "next_nodes": dispatch_agents,
            "active_steps": make_active_steps(plan_version, dispatch_indices),
            "actions": [
                f"{node_name}:dispatch:{i}:{a}"
                for i, a in zip(dispatch_indices, dispatch_agents)
            ],
            "invocations": {graph_name: 1},
            "include_source_context": include_src_map,
            "agent_input_mode": input_mode_map,
            "agent_instructions": instructions,
            "agent_data": agent_data_map,
        }

    return plan_router_node


def _collect_dependency_outputs(
    depends_on: list[int],
    plan: list[dict[str, Any]],
    agent_feedback: dict[str, Any],
    name_lookup: dict[str, str],
) -> str:
    """Build a prior-context block from completed dependency step outputs.

    Each completed step holds its own ``output`` (see the evaluator).  A step
    completed before that was kept has only the last ``agent_feedback`` of its
    agent.  Returns an empty string when no useful output is found.
    """
    if not depends_on:
        return ""

    parts: list[str] = []
    for dep_num in sorted(depends_on):
        dep_idx = dep_num - 1
        if dep_idx < 0 or dep_idx >= len(plan):
            continue
        dep_step = plan[dep_idx]
        raw_agent = dep_step.get("agent_name", "")
        safe_agent = _normalize_node_name(raw_agent)
        resolved = name_lookup.get(safe_agent, safe_agent)

        output = dep_step.get("output")
        if output is None:
            output = handoff_of(agent_feedback.get(resolved) or agent_feedback.get(safe_agent))
        if not output:
            continue

        dep_desc = dep_step.get("task", raw_agent) or raw_agent
        parts.append(
            f"[Result from step {dep_num} ({raw_agent})]\n{output}"
        )

    if not parts:
        return ""
    return "\n\n".join(parts)


def _collect_file_data_for_agent(
    generated_files: list[dict[str, Any]],
    depends_on: list[int],
    plan: list[dict[str, Any]],
) -> dict[str, str]:
    """Build structured file references from ``generated_files`` for an agent.

    Delegates to the shared ``format_generated_files_as_data`` utility so
    the key format (``attachment_N_*``) stays consistent across plan-router
    injection and sequential-chain forwarding.
    """
    if not generated_files:
        return {}

    result = format_generated_files_as_data(generated_files)

    if result:
        logger.info(
            "Injecting %d generated-file reference(s) as agent_data for deps %s",
            len(generated_files), depends_on,
        )
    return result


def _find_ready_steps(
    plan: list[dict[str, Any]],
    completed: set[int],
    name_lookup: dict[str, str],
    agent_names: set[str],
) -> list[tuple[int, dict[str, Any], str]]:
    """Return, for each agent, its first plan step whose dependencies are all satisfied.

    An agent runs once per round, with one instruction: its other steps follow in later rounds.

    Each entry is ``(step_index, step_dict, resolved_agent_name)``.
    Steps already in *completed* are skipped.  Steps with unresolvable
    agent names are skipped with a warning.
    """
    ready: list[tuple[int, dict[str, Any], str]] = []

    for idx, step in enumerate(plan):
        if idx in completed:
            continue

        deps = step.get("depends_on") or []
        dep_indices = {d - 1 for d in deps if isinstance(d, int)}
        if not dep_indices.issubset(completed):
            continue

        raw_agent = step.get("agent_name", "")
        safe_agent = _normalize_node_name(raw_agent)
        resolved_agent = name_lookup.get(safe_agent, safe_agent)

        if resolved_agent not in agent_names and safe_agent not in agent_names:
            logger.warning(
                "PlanRouter: agent '%s' from plan step %d not found in "
                "registered agents %s — skipping",
                raw_agent, idx, sorted(agent_names),
            )
            continue

        if resolved_agent not in (agent for _, _, agent in ready):
            ready.append((idx, step, resolved_agent))

    return ready


# ── helpers for rule / semantic / classifier modes ───────────────────

def _get_last_message_content(messages: list) -> str:
    for msg in reversed(messages):
        content = getattr(msg, "content", None)
        if content and isinstance(content, str) and content.strip():
            return content
    return ""


def _check_output_rule(content: str, config: dict[str, Any]) -> dict[str, str]:
    """Evaluate rule-based conditions against the content."""
    rules = config.get("rules", {})
    for route_name, keyword in rules.items():
        if keyword.lower() in content.lower():
            return {"route": route_name, "reason": f"Matched keyword: {keyword}"}
    return {"route": "default", "reason": "No rule matched"}


async def _check_output_semantic(content: str, config: dict[str, Any]) -> dict[str, str]:
    """Semantic routing using LLM to classify intent."""
    try:
        from app.features.workflow.llm_provider import init_chat_llm_from_db
        from app.features.settings.settings_manager import get_system_llm_config
        from langchain_core.messages import SystemMessage, HumanMessage

        routes = config.get("routes", {})
        if not routes:
            return {"route": "default", "reason": "No routes configured"}

        pii_guard_config = config.get("pii_guard_config")
        system_row = await get_system_llm_config("primary")
        llm = init_chat_llm_from_db(system_row, pii_guard_config=pii_guard_config)
        route_names = ", ".join(routes.keys())
        prompt = f"Classify the following into one of: {route_names}. Respond with only the route name."
        response = await llm.ainvoke([SystemMessage(content=prompt), HumanMessage(content=content)])
        chosen = response.content.strip().lower()
        if chosen in routes:
            return {"route": chosen, "reason": "Semantic classification"}
    except Exception as e:
        logger.warning("Semantic routing failed: %s", type(e).__name__)
    return {"route": "default", "reason": "Semantic fallback"}


async def _check_output_classifier(content: str, config: dict[str, Any]) -> dict[str, str]:
    return await _check_output_semantic(content, config)
