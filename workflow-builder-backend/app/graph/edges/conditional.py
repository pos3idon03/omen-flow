"""Generic conditional routing functions for LangGraph edges."""

from typing import Any, Callable, Union

from app.graph.state import WorkflowState
from app.utils.answer_words import approves
from app.utils.logger import get_logger

logger = get_logger(__name__)


def build_conditional_router(
    condition: str,
    default_target: str,
) -> Callable[[WorkflowState], Union[str, list[str]]]:
    """Build a routing function from a condition expression.

    Condition format examples:
      - "next_nodes"        -> routes based on state["next_nodes"]
      - "keyword:error->error_handler,success->success_handler"
      - simple target name  -> always routes to default_target
    """
    if condition == "next_nodes":
        return _route_by_next_nodes(default_target)
    if ":" in condition and "->" in condition:
        return _route_by_keyword_map(condition, default_target)
    return _route_static(default_target)


def build_approval_router(approved: str, rejected: str) -> Callable[[WorkflowState], str]:
    """Follow the answer that a reviewer has just given to an Approval. Whatever does not approve rejects."""
    def router(state: WorkflowState) -> str:
        return approved if approves(str(state["messages"][-1].content)) else rejected

    return router


def build_supervisor_router(
    valid_agent_names: set[str],
    fallback: str,
) -> Callable[[WorkflowState], Union[str, list[str]]]:
    """Route supervisor decisions to downstream agents.

    Sanitises the names in ``state["next_nodes"]`` (which come from the
    supervisor LLM and use the original node names with hyphens/spaces) so
    they match the graph-safe node keys produced by ``_safe_graph_name``.

    When ``next_nodes`` is empty (supervisor signals *finish*), the router
    returns *fallback* (typically the judge or END node).
    """

    def router(state: WorkflowState) -> Union[str, list[str]]:
        next_nodes = state.get("next_nodes") or []
        if not next_nodes:
            return fallback
        mapped: list[str] = []
        for name in next_nodes:
            safe = name.strip().lower().replace(" ", "_").replace("-", "_")
            if safe and safe in valid_agent_names:
                mapped.append(safe)
        if not mapped:
            return fallback
        result = mapped if len(mapped) > 1 else mapped[0]
        return result

    return router


def _route_by_next_nodes(
    fallback: str,
) -> Callable[[WorkflowState], Union[str, list[str]]]:
    """Route based on state['next_nodes'], falling back to a default."""

    def router(state: WorkflowState) -> Union[str, list[str]]:
        next_nodes = state.get("next_nodes") or []
        if not next_nodes:
            return fallback
        return next_nodes if len(next_nodes) > 1 else next_nodes[0]

    return router


def _route_by_keyword_map(
    condition: str,
    fallback: str,
) -> Callable[[WorkflowState], str]:
    """Parse 'keyword:pattern1->target1,pattern2->target2' conditions."""
    keyword_map = _parse_keyword_condition(condition)

    def router(state: WorkflowState) -> str:
        messages = state.get("messages", [])
        content = _get_last_content(messages)
        lower = content.lower()
        for pattern, target in keyword_map.items():
            if pattern in lower:
                logger.info("Conditional edge matched '%s' -> '%s'", pattern, target)
                return target
        return fallback

    return router


def _route_static(target: str) -> Callable[[WorkflowState], str]:
    def router(state: WorkflowState) -> str:
        return target
    return router


def _parse_keyword_condition(condition: str) -> dict[str, str]:
    """Parse 'keyword:pattern1->target1,pattern2->target2' into a dict."""
    result: dict[str, str] = {}
    try:
        _, mapping_str = condition.split(":", 1)
        pairs = mapping_str.split(",")
        for pair in pairs:
            if "->" in pair:
                pattern, target = pair.split("->", 1)
                if pattern.strip():  # no word is in every text
                    result[pattern.strip().lower()] = target.strip()
    except (ValueError, AttributeError):
        logger.warning("Could not parse condition: %s", condition)
    return result


def build_multi_target_router(
    targets: list[tuple[str, str | None]],
    fallback: str,
) -> Callable[[WorkflowState], Union[str, list[str]]]:
    """Route a node with multiple outgoing edges.

    *targets* is a list of ``(graph_name, condition_or_None)`` pairs.
    Conditional targets are evaluated in order; the first match wins.
    If no condition matches, *fallback* is returned (typically the first
    unconditional target or a supervisor-return node).

    Supported condition formats: ``"next_nodes"`` (route via
    ``state["next_nodes"]``), ``"keyword:…->…"`` (keyword matching on
    the last message), or a static target string.
    """
    next_nodes_targets: set[str] = set()
    keyword_maps: list[dict[str, str]] = []
    static_targets: list[str] = []

    all_target_names = {name for name, _ in targets}

    for target_name, condition in targets:
        if not condition:
            continue
        if condition == "next_nodes":
            next_nodes_targets.add(target_name)
        elif ":" in condition and "->" in condition:
            keyword_maps.append(_parse_keyword_condition(condition))
        else:
            static_targets.append(target_name)

    def router(state: WorkflowState) -> Union[str, list[str]]:
        if next_nodes_targets:
            next_nodes = state.get("next_nodes") or []
            matched: list[str] = []
            for name in next_nodes:
                safe = name.strip().lower().replace(" ", "_").replace("-", "_")
                if safe in next_nodes_targets:
                    matched.append(safe)
            if matched:
                return matched if len(matched) > 1 else matched[0]

        if keyword_maps:
            messages = state.get("messages", [])
            content = _get_last_content(messages)
            lower = content.lower()
            for kw_map in keyword_maps:
                for pattern, target in kw_map.items():
                    if pattern in lower and target in all_target_names:
                        logger.info(
                            "Multi-target router matched '%s' -> '%s'",
                            pattern, target,
                        )
                        return target

        if static_targets:
            return static_targets[0]

        return fallback

    return router


def build_plan_router_edge(
    agent_names: set[str],
    final_response_name: str,
    supervisor_name: str,
    *,
    clarifier_name: str = "_clarifier",
) -> Callable[[WorkflowState], Union[str, list[str]]]:
    """Route from the plan router node based on ``next_nodes`` state.

    The plan_router node sets ``next_nodes`` to one or more of:
    - Agent name(s) (dispatch next step(s) — multiple for parallel)
    - The final_response_name (all steps done)
    - The supervisor_name (replan on evaluation failure)
    - The clarifier_name (supervisor needs user input)

    Returns a list when multiple agents should execute in parallel.
    """
    all_valid = agent_names | {final_response_name, supervisor_name, clarifier_name}

    def router(state: WorkflowState) -> Union[str, list[str]]:
        next_nodes = state.get("next_nodes") or []
        if not next_nodes:
            return final_response_name

        resolved: list[str] = []
        for target in next_nodes:
            safe = target.strip().lower().replace(" ", "_").replace("-", "_")
            if safe in all_valid:
                resolved.append(safe)
            elif target in all_valid:
                resolved.append(target)
            else:
                logger.warning(
                    "Plan router: unknown target '%s', skipping", target,
                )

        if not resolved:
            return final_response_name
        if len(resolved) == 1:
            return resolved[0]
        return resolved

    return router


def build_evaluator_edge(
    plan_router_name: str,
    supervisor_name: str,
) -> Callable[[WorkflowState], str]:
    """Route from the evaluator node based on ``evaluation_status``.

    - "fail" -> supervisor (replan)
    - anything else -> plan_router (next step)
    """

    def router(state: WorkflowState) -> str:
        status = state.get("evaluation_status", "")
        if status == "fail":
            return supervisor_name
        return plan_router_name

    return router


def build_sequential_evaluator_edge(
    agent_graph_name: str,
    default_next: str,
    max_retries: int = 2,
    conditional_targets: dict[str, str] | None = None,
) -> Callable[[WorkflowState], str]:
    """Route from a sequential evaluator based on evaluation result and retry count.

    Routing priority:
    1. fail + retries remaining -> agent_graph_name (retry the agent)
    2. fail + retries exhausted -> default_next (proceed with warning)
    3. pass + state["next_nodes"] matches a conditional target -> that target
    4. pass (default) -> default_next (next agent or END)
    """
    conditional_targets = conditional_targets or {}

    def router(state: WorkflowState) -> str:
        status = state.get("evaluation_status", "")
        retries = (state.get("sequential_eval_retries") or {}).get(agent_graph_name, 0)

        if status == "fail":
            if retries < max_retries:
                return agent_graph_name
            logger.info(
                "Sequential evaluator edge: agent '%s' exhausted %d retries — proceeding to '%s'",
                agent_graph_name, max_retries, default_next,
            )
            return default_next

        if conditional_targets:
            next_nodes = state.get("next_nodes") or []
            for target in next_nodes:
                safe = target.strip().lower().replace(" ", "_").replace("-", "_")
                if safe in conditional_targets:
                    logger.info(
                        "Sequential evaluator edge: routing to conditional target '%s'",
                        safe,
                    )
                    return conditional_targets[safe]

        return default_next

    return router


def _get_last_content(messages: list) -> str:
    for msg in reversed(messages):
        content = getattr(msg, "content", None)
        if content and isinstance(content, str) and content.strip():
            return content
    return ""
