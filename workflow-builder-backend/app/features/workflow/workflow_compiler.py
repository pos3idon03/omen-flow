"""WorkflowCompiler: dynamically builds a LangGraph StateGraph from stored config."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.errors import GraphInterrupt
from langgraph.graph import StateGraph, START, END
from langgraph.types import RetryPolicy

from app.features.approvals.approval_expiry import PERIOD_KEY, is_period
from app.features.code_steps import ensure_all_approved
from app.features.governance.agent_identity import build_agent_identity
from app.features.guardrails.pii_guardrails import guard_in_run
from app.features.tracing.tracing_projects import get_workflow_project_name
from app.features.workflow.arrows import ANSWERS, APPROVED, REJECTED, has_supervisor, problem_with
from app.features.workflow.checkpoint_pool import get_async_postgres_saver
from app.features.workflow.llm_provider import makes_images, makes_videos, model_in_use
from app.features.workflow.node_factory import create_node_callable
from app.features.workflow.pause_gate import DEFAULT_CHANNEL, REVIEWER_CHANNELS
from app.features.workflow.workflow_manager import get_manifest
from app.graph.state import WorkflowState
from app.utils.agent_status_bus import get_status_bus
from app.graph.edges.conditional import (
    build_approval_router,
    build_conditional_router,
    build_evaluator_edge,
    build_multi_target_router,
    build_plan_router_edge,
    build_sequential_evaluator_edge,
    build_supervisor_router,
)

_DeferredRouter = tuple[dict[str, Any], str, dict[str, Any]]
_MakeCallable = Callable[[str, dict[str, Any]], Awaitable[Callable]]
from app.graph.nodes.router_node import problem_with_rule, problem_with_shape
from app.models.nodes import CONTROL_FLOW_TYPES
from app.models.prompt import prompt_of
from app.utils.errors import ActionCutOffError, ApprovalOutOfDateError, PromptShapeError, WorkflowCompilationError
from app.utils.logger import get_logger

logger = get_logger(__name__)

_NON_RETRYABLE_NAMES = frozenset({
    "graphinterrupt",
    "_guardapprovalrequired",
    "keyboardinterrupt",
    "systemexit",
    "generatorexit",
})


def _should_retry_node(exc: Exception) -> bool:
    """Decide whether a node-level exception warrants a graph retry.

    Retries transient errors (HTTP 5xx, connection issues, LLM overload)
    but skips interrupts, guard approvals, steps that have begun an action
    that may change something, and common programming bugs.
    """
    cls_name = type(exc).__name__.lower()
    if cls_name in _NON_RETRYABLE_NAMES:
        return False
    if isinstance(exc, (
        GraphInterrupt, ActionCutOffError, ApprovalOutOfDateError, KeyboardInterrupt, SystemExit, GeneratorExit,
    )):
        return False
    if isinstance(exc, (ValueError, TypeError, SyntaxError, ImportError, LookupError)):
        return False
    return True


AGENT_RETRY_POLICY = RetryPolicy(
    max_attempts=2,
    initial_interval=2.0,
    backoff_factor=2.0,
    max_interval=30.0,
    jitter=True,
    retry_on=_should_retry_node,
)

LIGHT_RETRY_POLICY = RetryPolicy(
    max_attempts=2,
    initial_interval=1.0,
    backoff_factor=2.0,
    max_interval=10.0,
    jitter=True,
    retry_on=_should_retry_node,
)

_HEAVY_RETRY_NODE_TYPES = frozenset({"agent", "supervisor", "rag"})


async def compile_workflow(
    workflow_id: str,
    manifest: dict[str, Any] | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Compile a workflow into a runnable LangGraph application.

    If *manifest* is provided it is used directly, avoiding a redundant
    database fetch (useful when the caller has already fetched it for
    hash comparison).

    Returns (compiled_graph, manifest).
    """
    if manifest is None:
        manifest = await get_manifest(workflow_id)

    get_workflow_project_name(manifest.get("name", ""), workflow_id)

    nodes = manifest.get("nodes", [])
    edges = manifest.get("edges", [])

    if not nodes:
        raise WorkflowCompilationError("Workflow has no nodes")

    _settle_arrows(nodes, edges)
    ensure_all_approved(nodes)
    builder = await _build(manifest, create_node_callable)

    checkpointer = await _create_checkpointer()
    compiled = builder.compile(checkpointer=checkpointer)

    logger.info(
        "Workflow '%s' compiled: %d nodes, %d edges",
        workflow_id,
        len(nodes),
        len(edges),
    )
    return compiled, manifest


async def check_workflow(manifest: dict[str, Any]) -> None:
    """Raise what ``compile_workflow`` would raise, for a workflow that need not be saved. It is changed: give a copy.

    Loads no tool, makes no step and stores nothing. Code that nobody has approved is no problem here.
    A supervisor is refused, because its steps cannot be left unmade.
    """
    if has_supervisor(manifest["nodes"]):
        raise WorkflowCompilationError("A workflow with a supervisor cannot be checked before it is saved.")

    async def not_made(*_: Any) -> Callable:
        return lambda state: {}

    _settle_arrows(manifest["nodes"], manifest["edges"])
    (await _build(manifest, not_made)).compile()


async def _build(manifest: dict[str, Any], make_callable: _MakeCallable) -> StateGraph:
    nodes, edges = manifest.get("nodes", []), manifest.get("edges", [])
    pii_guard_config = manifest.get("pii_guard_config")

    builder = StateGraph(WorkflowState)
    node_id_to_name, control_flow_ids, node_id_to_type, deferred_plan_routers = (
        await _register_nodes(
            builder,
            nodes,
            edges=edges,
            pii_guard_config=pii_guard_config,
            workflow_name=manifest.get("name", ""),
            make_callable=make_callable,
        )
    )

    orchestrated_supervisors = await _inject_all_orchestration(
        builder, nodes, edges, node_id_to_name, node_id_to_type,
        deferred_plan_routers=deferred_plan_routers,
        pii_guard_config=guard_in_run(pii_guard_config, nodes),
    )

    intercepted_edges = await _inject_sequential_evaluators(
        builder, nodes, edges, node_id_to_name, node_id_to_type,
        control_flow_ids, orchestrated_supervisors, make_callable,
    )

    _register_edges(
        builder, edges, node_id_to_name, control_flow_ids, node_id_to_type,
        orchestrated_supervisors=orchestrated_supervisors,
        intercepted_edge_ids=intercepted_edges,
    )
    return builder


def _settle_arrows(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
    _clear_conditions(nodes, edges)
    _check_arrows(nodes, edges)


def _clear_conditions(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
    """A step with one next step goes there, whatever condition an old or imported arrow has: it could name a step that no
    arrow leads to, or follow what an earlier Decision has chosen.

    Those of an Approval are its answers. A Decision gets its own in ``_prepare_decision``.
    """
    if has_supervisor(nodes):
        return
    approvals = {node["id"] for node in nodes if node["node_type"] == "human"}
    ways: dict[str, set[str]] = {}
    for edge in edges:
        ways.setdefault(edge["source_id"], set()).add(edge["target_id"])
    for edge in edges:
        if edge["source_id"] not in approvals and len(ways[edge["source_id"]]) == 1:
            edge["condition"] = None


def _check_arrows(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
    """Refuse a workflow whose arrows do not say what comes next. One with a supervisor has rules of its own."""
    supervised = has_supervisor(nodes)
    for node in nodes:
        config = node.get("config") or {}
        name = node.get("name") or node["node_type"]
        if node["node_type"] == "router":
            allowed = ("rule", "decision", "plan") if supervised else ("rule", "decision")
            if (config.get("router_type") or "rule") not in allowed:
                raise WorkflowCompilationError(
                    f"'{name}': this kind of Decision no longer exists. Please let it go by rules or ask a decision model.",
                )
        arrows = {(e["target_id"], e.get("condition")): e for e in edges if e["source_id"] == node["id"]}.values()
        if node["node_type"] == "human" and any(arrow.get("condition") in ANSWERS for arrow in arrows):
            if supervised:
                raise WorkflowCompilationError(f"'{name}': arrows for 'approved' and 'rejected' do not work together with a supervisor.")
            if (config.get("notification_channel") or DEFAULT_CHANNEL) not in REVIEWER_CHANNELS:
                raise WorkflowCompilationError(
                    f"'{name}' has arrows for 'approved' and 'rejected', so it must ask a reviewer, on the Approvals page or in Slack.",
                )
        if supervised:
            continue
        if problem := problem_with(node, list(arrows)):
            raise WorkflowCompilationError(problem)
    if supervised or any(node["node_type"] == "start" for node in nodes):
        return
    steps = {node["id"] for node in nodes if node["node_type"] not in CONTROL_FLOW_TYPES}
    if steps and steps <= {edge["target_id"] for edge in edges}:
        raise WorkflowCompilationError(
            "Nothing says which step comes first, as an arrow leads to every one. Please add a Start node and connect it to the first step.",
        )


async def _register_nodes(
    builder: StateGraph,
    nodes: list[dict[str, Any]],
    *,
    edges: list[dict[str, Any]] | None = None,
    pii_guard_config: dict[str, Any] | None = None,
    workflow_name: str = "",
    make_callable: _MakeCallable,
) -> tuple[dict[str, str], dict[str, str], dict[str, str], list[_DeferredRouter]]:
    """Add each node to the graph.

    Uses two passes so that supervisor nodes receive a fresh
    ``agent_manifest`` built from every agent in the workflow.

    RAG nodes connected to agents are *absorbed*: their config is
    injected into the downstream agent's ``rag_config`` so the agent
    queries the RAG store internally before its LLM call.  Absorbed
    RAG nodes are not added to the graph.

    Router nodes with ``router_type: "plan"`` are *deferred*: their
    full config (including agent_names, supervisor_name, etc.) is only
    known after orchestration topology is resolved.  They are returned
    in the ``deferred_plan_routers`` list for later registration.

    Returns ``(node_id_to_name, control_flow_ids, node_id_to_type, deferred_plan_routers)``.
    """
    edges = edges or []
    node_id_to_name: dict[str, str] = {}
    control_flow_ids: dict[str, str] = {}
    node_id_to_type: dict[str, str] = {}

    pending: list[tuple[dict[str, Any], str, dict[str, Any]]] = []
    node_data_by_id: dict[str, dict[str, Any]] = {}

    for node_data in nodes:
        node_id = node_data["id"]
        node_type = node_data["node_type"]
        node_id_to_type[node_id] = node_type
        node_data_by_id[node_id] = node_data

        if node_type in CONTROL_FLOW_TYPES:
            control_flow_ids[node_id] = node_type
            continue

        node_name = node_data.get("name", node_id)
        graph_name = _safe_graph_name(node_name, node_id)
        node_id_to_name[node_id] = graph_name

        config = node_data.setdefault("config", {})
        config["node_type"] = node_type
        config["node_name"] = node_name
        config["graph_name"] = graph_name
        config["description"] = node_data.get("description", "")
        config["_node_id"] = node_id
        config["_workflow_id"] = node_data.get("workflow_id", "")
        config["_workflow_name"] = workflow_name
        config["_department_id"] = node_data.get("department_id") or ""
        config["_status_bus"] = get_status_bus()
        try:
            prompt_of(config)
        except PromptShapeError as exc:
            raise WorkflowCompilationError(f"'{node_name}': {exc.message}") from None
        guard = guard_in_run(pii_guard_config, nodes, config.get("pii_guard_config"))
        if guard is not None:
            config["pii_guard_config"] = guard

        tool_names = [
            (s if isinstance(s, str) else s.get("name", "") or s.get("skill_name", ""))
            for s in (config.get("skills") or [])
            if (s if isinstance(s, str) else s.get("name") or s.get("skill_name"))
        ]
        config["_governed_identity"] = build_agent_identity(
            node_name=node_name,
            node_id=node_id,
            node_type=node_type,
            workflow_id=node_data.get("workflow_id", ""),
            tool_names=tool_names,
            config=config,
        )

        if node_type == "human":
            _normalise_human_node_config(config)

        pending.append((node_data, graph_name, config))

    absorbed_rag_ids = _absorb_rag_into_agents(
        edges, node_id_to_type, node_data_by_id, pending,
    )
    for rag_id in absorbed_rag_ids:
        node_id_to_name.pop(rag_id, None)

    pending = [
        (nd, gn, cfg)
        for nd, gn, cfg in pending
        if nd["id"] not in absorbed_rag_ids
    ]

    deferred_plan_routers: list[_DeferredRouter] = []
    deferred_ids: set[str] = set()
    for nd, gn, cfg in pending:
        if (
            cfg.get("node_type") == "router"
            and (cfg.get("router_type") or (nd.get("config") or {}).get("router_type")) == "plan"
        ):
            cfg["router_type"] = "plan"
            deferred_plan_routers.append((nd, gn, cfg))
            deferred_ids.add(nd["id"])
            logger.info(
                "Plan router '%s' deferred — will be registered during orchestration",
                gn,
            )

    pending = [
        (nd, gn, cfg) for nd, gn, cfg in pending
        if nd["id"] not in deferred_ids
    ]

    for nd, _gn, cfg in pending:
        if cfg.get("node_type") == "router":
            _prepare_decision(nd, cfg, edges, node_id_to_name, node_data_by_id)

    all_template_ids: list[str] = []
    for _, _, cfg in pending:
        if cfg.get("node_type") == "agent":
            all_template_ids.extend(cfg.get("template_ids") or [])

    template_name_map: dict[str, str] = {}
    template_meta_map: dict[str, dict[str, str]] = {}
    if all_template_ids:
        try:
            from app.dal import templates_dal
            tmpl_rows = await templates_dal.get_templates_by_ids(all_template_ids)
            template_name_map = {
                str(r["id"]): r.get("name", "Unnamed")
                for r in tmpl_rows
            }
            template_meta_map = {
                str(r["id"]): {
                    "name": r.get("name", "Unnamed"),
                    "file_type": r.get("file_type", ""),
                }
                for r in tmpl_rows
            }
        except Exception as exc:
            logger.warning("Failed to fetch template names for manifest: %s", exc)

    agent_manifest = [
        {
            "name": cfg["node_name"],
            "description": cfg.get("description", ""),
            "role": prompt_of(cfg).get("role", ""),
            "tools": [
                (s if isinstance(s, str) else s.get("name", "") or s.get("skill_name", ""))
                for s in (cfg.get("skills") or [])
                if (s if isinstance(s, str) else s.get("name") or s.get("skill_name"))
            ],
            "llm_model": model.get("name") or "",
            **({"makes_videos": "yes"} if makes_videos(model) else {"makes_images": "yes"} if makes_images(model) else {}),
            "templates": [
                template_name_map.get(tid, tid)
                for tid in (cfg.get("template_ids") or [])
            ],
        }
        for _, _, cfg in pending
        if cfg.get("node_type") == "agent"
        for model in [await model_in_use(cfg.get("llm_config"), may_make_media=True)]
    ]

    agent_template_map: dict[str, list[dict[str, str]]] = {}
    for _, _, cfg in pending:
        if cfg.get("node_type") != "agent":
            continue
        tids = cfg.get("template_ids") or []
        if not tids:
            continue
        tmpl_entries = [
            template_meta_map.get(tid, {"name": tid, "file_type": ""})
            for tid in tids
        ]
        agent_template_map[cfg["node_name"]] = tmpl_entries
    for nd, gn, cfg in deferred_plan_routers:
        cfg["agent_template_map"] = agent_template_map

    def _supervisor_routable(sup_id: str) -> list[str]:
        """Compute the routable agent_list for a supervisor from its edges.

        Includes agents and input-mode human (clarifier) nodes that are
        direct targets of the supervisor.  When a plan-mode router sits
        between the supervisor and agents, the function traverses
        through the router to discover agents on the other side so the
        supervisor's plan schema and prompt include them.
        """
        routable: list[str] = []
        seen: set[str] = set()
        intermediate_router_ids: list[str] = []
        for edge in edges:
            if edge["source_id"] != sup_id:
                continue
            tid = edge["target_id"]
            tname = node_id_to_name.get(tid)
            ttype = node_id_to_type.get(tid)
            if not tname or tname in seen:
                continue
            if ttype in ("agent", "human"):
                routable.append(tname)
                seen.add(tname)
            elif ttype == "router" and tid in deferred_ids:
                intermediate_router_ids.append(tid)

        for router_id in intermediate_router_ids:
            for edge in edges:
                if edge["source_id"] == router_id:
                    tid = edge["target_id"]
                elif edge["target_id"] == router_id:
                    tid = edge["source_id"]
                else:
                    continue
                tname = node_id_to_name.get(tid)
                ttype = node_id_to_type.get(tid)
                if not tname or tname in seen:
                    continue
                if ttype in ("agent", "human"):
                    routable.append(tname)
                    seen.add(tname)

        return routable

    input_node_names = [
        gn for _, gn, cfg in pending
        if cfg.get("node_type") == "human"
        and cfg.get("approval_mode", "input") == "input"
    ]

    _CLARIFIER_MARKERS = ("clarification", "clarifier")
    clarifier_names = []
    for _, gn, cfg in pending:
        if cfg.get("node_type") != "human":
            continue
        role = (prompt_of(cfg).get("role") or "").lower()
        name_lower = gn.lower()
        if any(m in role or m in name_lower for m in _CLARIFIER_MARKERS):
            clarifier_names.append(gn)

    for _node_data, graph_name, config in pending:
        if config.get("node_type") == "supervisor":
            config["agent_manifest"] = agent_manifest
            config["agent_list"] = _supervisor_routable(_node_data["id"])
            config["input_node_names"] = input_node_names
            all_clarifiers = list(clarifier_names)
            if _CLARIFIER_GRAPH_NAME not in all_clarifiers:
                all_clarifiers.append(_CLARIFIER_GRAPH_NAME)
            config["_clarifier_names"] = all_clarifiers
        callable_fn = await make_callable(config["node_type"], config)
        node_type = config.get("node_type", "")
        retry = AGENT_RETRY_POLICY if node_type in _HEAVY_RETRY_NODE_TYPES else LIGHT_RETRY_POLICY
        builder.add_node(graph_name, callable_fn, retry=retry)

    return node_id_to_name, control_flow_ids, node_id_to_type, deferred_plan_routers


def _absorb_rag_into_agents(
    edges: list[dict[str, Any]],
    node_id_to_type: dict[str, str],
    node_data_by_id: dict[str, dict[str, Any]],
    pending: list[tuple[dict[str, Any], str, dict[str, Any]]],
) -> set[str]:
    """Detect RAG→Agent edges and inject ``rag_config`` into the agent.

    Returns the set of RAG node IDs that were absorbed (and should be
    excluded from the graph).
    """
    rag_to_agent: dict[str, str] = {}
    for edge in edges:
        src = edge["source_id"]
        tgt = edge["target_id"]
        if (
            node_id_to_type.get(src) == "rag"
            and node_id_to_type.get(tgt) == "agent"
        ):
            rag_to_agent[src] = tgt

    if not rag_to_agent:
        return set()

    agent_cfg_map: dict[str, dict[str, Any]] = {
        nd["id"]: cfg for nd, _gn, cfg in pending
    }

    absorbed: set[str] = set()
    for rag_id, agent_id in rag_to_agent.items():
        rag_data = node_data_by_id.get(rag_id)
        agent_cfg = agent_cfg_map.get(agent_id)
        if not rag_data or not agent_cfg:
            continue

        rag_cfg = rag_data.get("config", {})
        agent_cfg["rag_config"] = {
            "rag_store_id": rag_cfg.get("rag_store_id", ""),
            "top_k": rag_cfg.get("top_k", 5),
            "use_graph": rag_cfg.get("use_graph", True),
            "use_vector": rag_cfg.get("use_vector", True),
            "node_name": rag_data.get("name", "rag"),
            "description": rag_data.get("description", ""),
        }
        absorbed.add(rag_id)
        logger.info(
            "RAG node '%s' absorbed into agent '%s' as rag_config",
            rag_data.get("name", rag_id),
            agent_cfg.get("node_name", agent_id),
        )

    return absorbed


async def _inject_all_orchestration(
    builder: StateGraph,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    node_id_to_name: dict[str, str],
    node_id_to_type: dict[str, str],
    *,
    deferred_plan_routers: list[_DeferredRouter] | None = None,
    pii_guard_config: dict[str, Any] | None = None,
) -> set[str]:
    """Inject orchestration nodes for every supervisor in the workflow.

    Detects the supervisor → plan-router → agents topology using the
    deferred plan routers identified during ``_register_nodes``.  The
    user-visible router node is registered here with its full plan-mode
    config, and invisible evaluator / final_response nodes are injected.

    Returns the set of supervisor graph-names that have been orchestrated
    so that ``_register_edges`` can skip their traditional wiring.
    """
    deferred_plan_routers = deferred_plan_routers or []
    supervisor_ids = {
        nid for nid, ntype in node_id_to_type.items() if ntype == "supervisor"
    }
    if not supervisor_ids:
        return set()

    deferred_by_id: dict[str, _DeferredRouter] = {
        nd["id"]: (nd, gn, cfg) for nd, gn, cfg in deferred_plan_routers
    }

    fallback_template_map: dict[str, list[str]] = {}
    if deferred_plan_routers:
        first_cfg = deferred_plan_routers[0][2]
        fallback_template_map = first_cfg.get("agent_template_map") or {}

    # The evaluator judges the text of each agent under the guard of that agent.
    agent_guards = {
        node_id_to_name[node["id"]]: node["config"].get("pii_guard_config")
        for node in nodes if node_id_to_type.get(node["id"]) == "agent"
    }

    orchestrated: set[str] = set()

    for sup_id in supervisor_ids:
        sup_name = node_id_to_name.get(sup_id)
        if not sup_name:
            continue

        router_id: str | None = None
        router_graph_name: str | None = None
        router_entry: _DeferredRouter | None = None

        for edge in edges:
            if edge["source_id"] != sup_id:
                continue
            tid = edge["target_id"]
            if tid in deferred_by_id:
                router_id = tid
                router_entry = deferred_by_id[tid]
                router_graph_name = router_entry[1]
                break

        if not router_id or not router_entry or not router_graph_name:
            agent_targets: set[str] = set()
            for edge in edges:
                if edge["source_id"] != sup_id:
                    continue
                tid = edge["target_id"]
                tname = node_id_to_name.get(tid)
                ttype = node_id_to_type.get(tid)
                if tname and ttype == "agent":
                    agent_targets.add(tname)
            if not agent_targets:
                continue

            sup_data = next((n for n in nodes if n["id"] == sup_id), None)
            sup_llm_config = (sup_data.get("config") or {}).get("llm_config") if sup_data else None

            await _inject_orchestration_nodes_hidden(
                builder, sup_name, agent_targets,
                supervisor_llm_config=sup_llm_config,
                pii_guard_config=pii_guard_config,
                agent_guards=agent_guards,
                agent_template_map=fallback_template_map,
            )
            orchestrated.add(sup_name)
            continue

        agent_targets_via_router: set[str] = set()
        for edge in edges:
            if edge["source_id"] == router_id:
                other_id = edge["target_id"]
            elif edge["target_id"] == router_id:
                other_id = edge["source_id"]
            else:
                continue
            tname = node_id_to_name.get(other_id)
            ttype = node_id_to_type.get(other_id)
            if tname and ttype == "agent":
                agent_targets_via_router.add(tname)

        if not agent_targets_via_router:
            continue

        sup_data = next((n for n in nodes if n["id"] == sup_id), None)
        sup_llm_config = (sup_data.get("config") or {}).get("llm_config") if sup_data else None

        await _inject_orchestration_with_visible_router(
            builder,
            sup_name,
            router_graph_name,
            router_entry[2],
            agent_targets_via_router,
            supervisor_llm_config=sup_llm_config,
            pii_guard_config=pii_guard_config,
            agent_guards=agent_guards,
        )
        orchestrated.add(sup_name)

    return orchestrated


_EVALUATOR_GRAPH_NAME = "_evaluator"
_FINAL_RESPONSE_GRAPH_NAME = "_final_response"
_CLARIFIER_GRAPH_NAME = "_clarifier"


async def _inject_orchestration_with_visible_router(
    builder: StateGraph,
    supervisor_name: str,
    router_name: str,
    router_config: dict[str, Any],
    agent_names: set[str],
    *,
    supervisor_llm_config: dict[str, Any] | None = None,
    pii_guard_config: dict[str, Any] | None = None,
    agent_guards: dict[str, dict[str, Any] | None],
) -> None:
    """Register the user-visible plan router and inject evaluator / final_response.

    The router node was deferred during ``_register_nodes`` because its
    config needed plan-mode details (agent list, supervisor name, etc.).
    This function completes that config, registers the router, injects
    the hidden evaluator and final-response nodes, and wires all edges
    for the Plan-and-Execute orchestration loop:

      Supervisor -> Router(plan) -> Agent -> Evaluator -> Router (loop)
                                                       -> Supervisor (replan)
      Router -> FinalResponse -> END (when all steps done)
    """
    router_config["agent_names"] = list(agent_names)
    router_config["final_response_name"] = _FINAL_RESPONSE_GRAPH_NAME
    router_config["supervisor_name"] = supervisor_name
    router_config["clarifier_name"] = _CLARIFIER_GRAPH_NAME

    evaluator_config = {
        "node_type": "evaluator",
        "node_name": _EVALUATOR_GRAPH_NAME,
        "graph_name": _EVALUATOR_GRAPH_NAME,
        "agent_guards": agent_guards,
    }
    final_response_config = {
        "node_type": "final_response",
        "node_name": _FINAL_RESPONSE_GRAPH_NAME,
        "graph_name": _FINAL_RESPONSE_GRAPH_NAME,
        "llm_config": supervisor_llm_config,
        "pii_guard_config": pii_guard_config,
    }
    clarifier_config = {
        "node_type": "human",
        "node_name": _CLARIFIER_GRAPH_NAME,
        "graph_name": _CLARIFIER_GRAPH_NAME,
        "description": "The orchestrator needs additional information to proceed.",
        "notification_channel": "chat",
    }

    router_fn = await create_node_callable("router", router_config)
    evaluator_fn = await create_node_callable("evaluator", evaluator_config)
    final_response_fn = await create_node_callable("final_response", final_response_config)
    clarifier_fn = await create_node_callable("human", clarifier_config)

    builder.add_node(router_name, router_fn, retry=LIGHT_RETRY_POLICY)
    builder.add_node(_EVALUATOR_GRAPH_NAME, evaluator_fn, retry=LIGHT_RETRY_POLICY)
    builder.add_node(_FINAL_RESPONSE_GRAPH_NAME, final_response_fn, retry=AGENT_RETRY_POLICY)
    builder.add_node(_CLARIFIER_GRAPH_NAME, clarifier_fn, retry=LIGHT_RETRY_POLICY)

    builder.add_edge(supervisor_name, router_name)

    plan_router_fn_edge = build_plan_router_edge(
        agent_names, _FINAL_RESPONSE_GRAPH_NAME, supervisor_name,
        clarifier_name=_CLARIFIER_GRAPH_NAME,
    )
    path_map: dict[str, str] = {name: name for name in agent_names}
    path_map[_FINAL_RESPONSE_GRAPH_NAME] = _FINAL_RESPONSE_GRAPH_NAME
    path_map[supervisor_name] = supervisor_name
    path_map[_CLARIFIER_GRAPH_NAME] = _CLARIFIER_GRAPH_NAME
    builder.add_conditional_edges(router_name, plan_router_fn_edge, path_map)

    for agent_name in agent_names:
        builder.add_edge(agent_name, _EVALUATOR_GRAPH_NAME)

    evaluator_edge_fn = build_evaluator_edge(router_name, supervisor_name)
    builder.add_conditional_edges(
        _EVALUATOR_GRAPH_NAME,
        evaluator_edge_fn,
        {
            router_name: router_name,
            supervisor_name: supervisor_name,
        },
    )

    builder.add_edge(_CLARIFIER_GRAPH_NAME, supervisor_name)
    builder.add_edge(_FINAL_RESPONSE_GRAPH_NAME, END)

    logger.info(
        "Orchestration with visible router: supervisor='%s' -> router='%s' -> "
        "agents=%s -> evaluator -> (router | supervisor), "
        "router -> _clarifier -> supervisor, "
        "router -> final_response -> END",
        supervisor_name, router_name, sorted(agent_names),
    )


async def _inject_orchestration_nodes_hidden(
    builder: StateGraph,
    supervisor_name: str,
    agent_names: set[str],
    *,
    supervisor_llm_config: dict[str, Any] | None = None,
    pii_guard_config: dict[str, Any] | None = None,
    agent_guards: dict[str, dict[str, Any] | None],
    agent_template_map: dict[str, list[dict[str, str]]] | None = None,
) -> None:
    """Fallback: auto-inject a hidden plan router when no user-placed router exists.

    Creates a hidden ``_plan_router`` (using the router node with plan
    mode), evaluator, and final_response.  This path triggers when the
    user connects a supervisor directly to agents without a visible
    router node in between.

      Supervisor -> _plan_router -> Agent -> Evaluator -> _plan_router (loop)
                                                       -> Supervisor (replan)
      _plan_router -> FinalResponse -> END
    """
    _hidden_router_name = "_plan_router"

    hidden_router_config = {
        "node_type": "router",
        "node_name": _hidden_router_name,
        "graph_name": _hidden_router_name,
        "router_type": "plan",
        "agent_names": list(agent_names),
        "final_response_name": _FINAL_RESPONSE_GRAPH_NAME,
        "supervisor_name": supervisor_name,
        "clarifier_name": _CLARIFIER_GRAPH_NAME,
        "agent_template_map": agent_template_map or {},
    }

    evaluator_config = {
        "node_type": "evaluator",
        "node_name": _EVALUATOR_GRAPH_NAME,
        "graph_name": _EVALUATOR_GRAPH_NAME,
        "agent_guards": agent_guards,
    }
    final_response_config = {
        "node_type": "final_response",
        "node_name": _FINAL_RESPONSE_GRAPH_NAME,
        "graph_name": _FINAL_RESPONSE_GRAPH_NAME,
        "llm_config": supervisor_llm_config,
        "pii_guard_config": pii_guard_config,
    }
    clarifier_config = {
        "node_type": "human",
        "node_name": _CLARIFIER_GRAPH_NAME,
        "graph_name": _CLARIFIER_GRAPH_NAME,
        "description": "The orchestrator needs additional information to proceed.",
        "notification_channel": "chat",
    }

    router_fn = await create_node_callable("router", hidden_router_config)
    evaluator_fn = await create_node_callable("evaluator", evaluator_config)
    final_response_fn = await create_node_callable("final_response", final_response_config)
    clarifier_fn = await create_node_callable("human", clarifier_config)

    builder.add_node(_hidden_router_name, router_fn, retry=LIGHT_RETRY_POLICY)
    builder.add_node(_EVALUATOR_GRAPH_NAME, evaluator_fn, retry=LIGHT_RETRY_POLICY)
    builder.add_node(_FINAL_RESPONSE_GRAPH_NAME, final_response_fn, retry=AGENT_RETRY_POLICY)
    builder.add_node(_CLARIFIER_GRAPH_NAME, clarifier_fn, retry=LIGHT_RETRY_POLICY)

    builder.add_edge(supervisor_name, _hidden_router_name)

    plan_router_fn_edge = build_plan_router_edge(
        agent_names, _FINAL_RESPONSE_GRAPH_NAME, supervisor_name,
        clarifier_name=_CLARIFIER_GRAPH_NAME,
    )
    path_map: dict[str, str] = {name: name for name in agent_names}
    path_map[_FINAL_RESPONSE_GRAPH_NAME] = _FINAL_RESPONSE_GRAPH_NAME
    path_map[supervisor_name] = supervisor_name
    path_map[_CLARIFIER_GRAPH_NAME] = _CLARIFIER_GRAPH_NAME
    builder.add_conditional_edges(_hidden_router_name, plan_router_fn_edge, path_map)

    for agent_name in agent_names:
        builder.add_edge(agent_name, _EVALUATOR_GRAPH_NAME)

    evaluator_edge_fn = build_evaluator_edge(_hidden_router_name, supervisor_name)
    builder.add_conditional_edges(
        _EVALUATOR_GRAPH_NAME,
        evaluator_edge_fn,
        {
            _hidden_router_name: _hidden_router_name,
            supervisor_name: supervisor_name,
        },
    )

    builder.add_edge(_CLARIFIER_GRAPH_NAME, supervisor_name)
    builder.add_edge(_FINAL_RESPONSE_GRAPH_NAME, END)

    logger.info(
        "Hidden orchestration nodes injected: supervisor='%s' -> _plan_router -> "
        "agents=%s -> evaluator -> (_plan_router | supervisor), "
        "_plan_router -> _clarifier -> supervisor, "
        "_plan_router -> final_response -> END",
        supervisor_name, sorted(agent_names),
    )


async def _inject_sequential_evaluators(
    builder: StateGraph,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    node_id_to_name: dict[str, str],
    node_id_to_type: dict[str, str],
    control_flow_ids: dict[str, str],
    orchestrated_supervisors: set[str],
    make_callable: _MakeCallable,
) -> set[str]:
    """Inject evaluators between agents in sequential (supervisor-free) chains.

    Detects agent nodes that are NOT orchestrated by a supervisor and
    have outgoing edges to other agents or to END. For each such agent,
    a hidden sequential evaluator is injected that validates the agent's
    output against its configured task description.

    Returns the set of edge IDs that were intercepted (so _register_edges
    can skip them).
    """
    orchestrated_supervisors = orchestrated_supervisors or set()

    supervisor_ids = {
        nid for nid, ntype in node_id_to_type.items() if ntype == "supervisor"
    }
    orchestrated_sup_ids = {
        nid for nid in supervisor_ids
        if node_id_to_name.get(nid) in orchestrated_supervisors
    }

    orchestrated_agent_ids: set[str] = set()
    for edge in edges:
        src = edge["source_id"]
        tid = edge["target_id"]
        if src in orchestrated_sup_ids and node_id_to_type.get(tid) == "agent":
            orchestrated_agent_ids.add(tid)
        if src in supervisor_ids and node_id_to_type.get(tid) == "agent":
            orchestrated_agent_ids.add(tid)

    node_data_by_id: dict[str, dict[str, Any]] = {n["id"]: n for n in nodes}

    free_agent_ids = {
        nid for nid, ntype in node_id_to_type.items()
        if ntype == "agent" and nid not in orchestrated_agent_ids
    }

    if not free_agent_ids:
        return set()

    agent_outgoing: dict[str, list[dict[str, Any]]] = {}
    agent_conditional_targets: dict[str, dict[str, str]] = {}

    for edge in edges:
        source_id = edge["source_id"]
        target_id = edge["target_id"]

        if source_id not in free_agent_ids:
            continue

        target_type = node_id_to_type.get(target_id) or control_flow_ids.get(target_id, "")
        if target_type not in ("agent", "human", "end"):
            continue

        condition = edge.get("condition")
        if condition:
            target_name = node_id_to_name.get(target_id)
            if target_name and target_name not in orchestrated_supervisors:
                agent_conditional_targets.setdefault(source_id, {})[target_name] = target_name
        else:
            agent_outgoing.setdefault(source_id, []).append(edge)

    intercepted_edge_ids: set[str] = set()

    for agent_id in free_agent_ids:
        outgoing = agent_outgoing.get(agent_id, [])
        if not outgoing:
            continue

        agent_graph_name = node_id_to_name.get(agent_id)
        if not agent_graph_name:
            continue

        node_data = node_data_by_id.get(agent_id, {})
        config = node_data.get("config", {})
        prompt = prompt_of(config)
        task_description = (
            prompt.get("task")
            or prompt.get("role")
            or node_data.get("description", "")
            or agent_graph_name
        )

        eval_name = f"_seq_eval_{agent_graph_name}"
        max_retries = config.get("max_eval_retries", 2)

        eval_config = {
            "node_type": "sequential_evaluator",
            "node_name": eval_name,
            "graph_name": eval_name,
            "agent_name": node_data.get("name", agent_graph_name),
            "agent_graph_name": agent_graph_name,
            "task_description": task_description,
            "max_retries": max_retries,
            "pii_guard_config": config.get("pii_guard_config"),
        }

        eval_fn = await make_callable("sequential_evaluator", eval_config)
        builder.add_node(eval_name, eval_fn, retry=LIGHT_RETRY_POLICY)

        builder.add_edge(agent_graph_name, eval_name)

        default_next_edge = outgoing[0]
        default_target_id = default_next_edge["target_id"]
        target_cf = control_flow_ids.get(default_target_id)

        if target_cf == "end":
            default_next = END
        else:
            default_next = node_id_to_name.get(default_target_id, END)

        conditional_targets = agent_conditional_targets.get(agent_id, {})

        path_map: dict[str, str] = {agent_graph_name: agent_graph_name}
        if default_next == END:
            path_map[END] = END
        else:
            path_map[default_next] = default_next
        for ct_name in conditional_targets.values():
            path_map[ct_name] = ct_name

        eval_edge_fn = build_sequential_evaluator_edge(
            agent_graph_name=agent_graph_name,
            default_next=default_next,
            max_retries=max_retries,
            conditional_targets=conditional_targets if conditional_targets else None,
        )
        builder.add_conditional_edges(eval_name, eval_edge_fn, path_map)

        for edge in outgoing:
            edge_id = edge.get("id")
            if edge_id:
                intercepted_edge_ids.add(edge_id)

        for edge in edges:
            if (
                edge["source_id"] == agent_id
                and edge.get("condition")
                and edge.get("id")
            ):
                target_name = node_id_to_name.get(edge["target_id"])
                if target_name and target_name in conditional_targets:
                    intercepted_edge_ids.add(edge["id"])

        logger.debug(  # a proposed workflow comes here too, and its names are not for the log
            "Sequential evaluator injected: '%s' -> '%s' -> '%s' "
            "(max_retries=%d, conditional_targets=%s)",
            agent_graph_name, eval_name, default_next,
            max_retries, sorted(conditional_targets.keys()) if conditional_targets else "none",
        )

    return intercepted_edge_ids


def _register_edges(
    builder: StateGraph,
    edges: list[dict[str, Any]],
    node_id_to_name: dict[str, str],
    control_flow_ids: dict[str, str],
    node_id_to_type: dict[str, str],
    *,
    orchestrated_supervisors: set[str] | None = None,
    intercepted_edge_ids: set[str] | None = None,
) -> None:
    """Wire edges between nodes, mapping start/end nodes to LangGraph START/END.

    Edges originating from a *supervisor* node are treated specially:
    they are collected and wired as a single conditional edge that
    routes via ``state["next_nodes"]``, with agent targets executed
    conditionally and non-agent targets used as the continuation
    after agents complete.

    When ``orchestrated_supervisors`` is provided, those supervisors
    use the Plan-and-Execute orchestration pattern (plan_router,
    evaluator, final_response) and their agent edges are skipped
    here (already wired by ``_inject_orchestration_nodes``).

    When ``intercepted_edge_ids`` is provided, those edges have been
    replaced by sequential evaluator injection and are skipped.

    The arrows of a Decision, and those of an Approval for one answer, may lead to END
    as one of several ways.

    Edges involving absorbed RAG nodes (not in ``node_id_to_name``)
    are silently skipped.

    Standard edges are grouped by source node so that nodes with
    multiple outgoing edges (e.g. agent-to-agent + supervisor-return)
    are consolidated into a single conditional routing call, avoiding
    duplicate ``add_edge`` calls on the same source.
    """
    orchestrated_supervisors = orchestrated_supervisors or set()
    has_explicit_start = "start" in control_flow_ids.values()
    has_explicit_end = "end" in control_flow_ids.values()

    supervisor_ids = {
        nid for nid, ntype in node_id_to_type.items() if ntype == "supervisor"
    }

    orchestrated_sup_ids = {
        nid for nid in supervisor_ids
        if node_id_to_name.get(nid) in orchestrated_supervisors
    }

    orchestrated_router_ids: set[str] = set()
    for edge in edges:
        if edge["source_id"] in orchestrated_sup_ids:
            tid = edge["target_id"]
            if node_id_to_type.get(tid) == "router":
                orchestrated_router_ids.add(tid)

    orchestrated_agent_ids: set[str] = set()
    for edge in edges:
        src = edge["source_id"]
        tid = edge["target_id"]
        if src in orchestrated_sup_ids and node_id_to_type.get(tid) == "agent":
            orchestrated_agent_ids.add(tid)
        if src in orchestrated_router_ids and node_id_to_type.get(tid) == "agent":
            orchestrated_agent_ids.add(tid)
        if tid in orchestrated_router_ids and node_id_to_type.get(src) == "agent":
            orchestrated_agent_ids.add(src)

    orchestrated_node_ids = orchestrated_sup_ids | orchestrated_router_ids | orchestrated_agent_ids

    non_orchestrated_sup_ids = supervisor_ids - orchestrated_sup_ids

    intercepted_edge_ids = intercepted_edge_ids or set()

    supervisor_outgoing: dict[str, list[dict[str, Any]]] = {}
    standard_edges: list[dict[str, Any]] = []

    for edge in edges:
        if edge.get("id") in intercepted_edge_ids:
            continue

        source_id = edge["source_id"]
        target_id = edge["target_id"]

        if source_id in orchestrated_sup_ids:
            if node_id_to_type.get(target_id) in ("agent", "router"):
                continue
            if control_flow_ids.get(target_id) == "end":
                continue
            standard_edges.append(edge)
            continue

        if source_id in orchestrated_router_ids:
            if node_id_to_type.get(target_id) == "agent":
                continue
            if control_flow_ids.get(target_id) == "end":
                continue
            standard_edges.append(edge)
            continue

        if target_id in orchestrated_router_ids and source_id in orchestrated_agent_ids:
            continue

        if source_id in orchestrated_agent_ids and target_id in orchestrated_node_ids:
            continue

        if control_flow_ids.get(source_id) == "start":
            standard_edges.append(edge)
        elif source_id in non_orchestrated_sup_ids:
            supervisor_outgoing.setdefault(source_id, []).append(edge)
        else:
            standard_edges.append(edge)

    source_targets: dict[str, list[tuple[str, str | None]]] = {}

    for edge in standard_edges:
        source_id = edge["source_id"]
        target_id = edge["target_id"]
        source_cf = control_flow_ids.get(source_id)
        target_cf = control_flow_ids.get(target_id)

        if source_cf == "trigger":
            continue

        if source_cf == "start":
            target_name = node_id_to_name.get(target_id)
            if target_name:
                builder.add_edge(START, target_name)
            continue

        if target_cf == "end" and (node_id_to_type.get(source_id) == "router" or edge.get("condition") in ANSWERS):
            source_targets.setdefault(node_id_to_name[source_id], []).append((END, edge["condition"]))
            continue

        if target_cf == "end":
            source_name = node_id_to_name.get(source_id)
            if source_name and source_name not in orchestrated_supervisors:
                builder.add_edge(source_name, END)
            continue

        source_type = node_id_to_type.get(source_id, "")
        if source_type in ("agent", "human") and target_id in non_orchestrated_sup_ids:
            continue

        source_name = node_id_to_name.get(source_id)
        target_name = node_id_to_name.get(target_id)
        if not source_name or not target_name:
            continue

        condition = edge.get("condition")
        source_targets.setdefault(source_name, []).append(
            (target_name, condition),
        )

    supervisor_return_targets: dict[str, str] = {}

    for sup_id, out_edges in supervisor_outgoing.items():
        skipped = _wire_supervisor_edges(
            builder, sup_id, out_edges,
            node_id_to_name, node_id_to_type, control_flow_ids,
            skip_return_for=set(source_targets.keys()),
        )
        supervisor_return_targets.update(skipped)

    for agent_name, sup_name in supervisor_return_targets.items():
        source_targets.setdefault(agent_name, []).append((sup_name, None))

    for source_name, targets in source_targets.items():
        after = {condition: target_name for target_name, condition in targets if condition in ANSWERS}
        if after:
            builder.add_conditional_edges(
                source_name, build_approval_router(after.get(APPROVED, END), after.get(REJECTED, END)), [*after.values(), END],
            )
        elif len(targets) == 1:
            target_name, condition = targets[0]
            if condition:
                router_fn = build_conditional_router(condition, target_name)
                builder.add_conditional_edges(source_name, router_fn)
            else:
                builder.add_edge(source_name, target_name)
        else:
            _wire_multi_target(builder, source_name, targets)

    if not has_explicit_start:
        _apply_heuristic_entries(builder, edges, node_id_to_name)
    if not has_explicit_end and not orchestrated_supervisors:
        _apply_heuristic_exits(builder, edges, node_id_to_name)


def _wire_multi_target(
    builder: StateGraph,
    source_name: str,
    targets: list[tuple[str, str | None]],
) -> None:
    """Consolidate multiple outgoing edges from one node into conditional routing.

    Picks the first unconditional target as the fallback.  If all edges are
    conditional the first conditional target is the fallback.
    """
    fallback: str | None = None
    for tname, cond in targets:
        if not cond:
            fallback = tname
            break
    if fallback is None:
        fallback = targets[0][0]

    router_fn = build_multi_target_router(targets, fallback)
    path_map: dict[str, str] = {tname: tname for tname, _ in targets}
    builder.add_conditional_edges(source_name, router_fn, path_map)
    logger.info(
        "Node '%s': consolidated %d outgoing edges into conditional routing "
        "(targets=%s, fallback='%s')",
        source_name,
        len(targets),
        sorted(path_map.keys()),
        fallback,
    )


def _wire_supervisor_edges(
    builder: StateGraph,
    sup_id: str,
    out_edges: list[dict[str, Any]],
    node_id_to_name: dict[str, str],
    node_id_to_type: dict[str, str],
    control_flow_ids: dict[str, str],
    *,
    skip_return_for: set[str] | None = None,
) -> dict[str, str]:
    """Build conditional routing for a single supervisor node.

    Agent and human (input) targets are routable with auto loop-back.
    The supervisor is the sole node that connects to END.

    When *skip_return_for* is given, return edges are **not** added for
    agents/humans whose graph-name appears in the set (they have their
    own outgoing edges that will be consolidated separately).  The
    skipped mappings ``{agent_name: supervisor_name}`` are returned so
    the caller can merge them into the consolidated routing.
    """
    skip_return_for = skip_return_for or set()
    sup_name = node_id_to_name[sup_id]

    routable_targets: set[str] = set()
    agent_only_targets: set[str] = set()
    human_targets: set[str] = set()
    continuation_targets: list[str] = []

    for edge in out_edges:
        target_id = edge["target_id"]
        target_cf = control_flow_ids.get(target_id)

        if target_cf == "end":
            continuation_targets.append(END)
            continue

        target_name = node_id_to_name.get(target_id)
        if not target_name:
            continue

        target_type = node_id_to_type.get(target_id, "")
        if target_type == "agent":
            routable_targets.add(target_name)
            agent_only_targets.add(target_name)
        elif target_type == "human":
            routable_targets.add(target_name)
            human_targets.add(target_name)
        else:
            continuation_targets.append(target_name)

    fallback = continuation_targets[0] if continuation_targets else END

    if not routable_targets:
        if fallback == END:
            builder.add_edge(sup_name, END)
        else:
            builder.add_edge(sup_name, fallback)
        return {}

    path_map: dict[str, str] = {name: name for name in routable_targets}
    if fallback == END:
        path_map[END] = END
    else:
        path_map[fallback] = fallback

    router_fn = build_supervisor_router(routable_targets, fallback)
    builder.add_conditional_edges(sup_name, router_fn, path_map)

    skipped_returns: dict[str, str] = {}

    for agent_name in agent_only_targets:
        if agent_name in skip_return_for:
            skipped_returns[agent_name] = sup_name
        else:
            builder.add_edge(agent_name, sup_name)

    for human_name in human_targets:
        if human_name in skip_return_for:
            skipped_returns[human_name] = sup_name
        else:
            builder.add_edge(human_name, sup_name)

    logger.info(
        "Supervisor '%s': conditional routing to %s (agents=%s, input=%s), "
        "finish -> '%s'%s",
        sup_name,
        sorted(routable_targets),
        sorted(agent_only_targets),
        sorted(human_targets),
        fallback,
        f", skipped returns for {sorted(skipped_returns)}"
        if skipped_returns else "",
    )
    return skipped_returns


def _apply_heuristic_entries(
    builder: StateGraph,
    edges: list[dict[str, Any]],
    node_id_to_name: dict[str, str],
) -> None:
    """Fallback: nodes that are never a target become entry points."""
    entry_ids = _find_entry_nodes(edges, set(node_id_to_name.keys()))
    for entry_id in entry_ids:
        builder.add_edge(START, node_id_to_name[entry_id])


def _apply_heuristic_exits(
    builder: StateGraph,
    edges: list[dict[str, Any]],
    node_id_to_name: dict[str, str],
) -> None:
    """Fallback: nodes that are never a source become exit points."""
    exit_ids = _find_exit_nodes(edges, set(node_id_to_name.keys()))
    for exit_id in exit_ids:
        builder.add_edge(node_id_to_name[exit_id], END)


def _find_entry_nodes(
    edges: list[dict[str, Any]],
    all_node_ids: set[str],
) -> list[str]:
    """Nodes that are never a target are entry points."""
    targets = {e["target_id"] for e in edges}
    entries = [nid for nid in all_node_ids if nid not in targets]
    return entries or list(all_node_ids)[:1]


def _find_exit_nodes(
    edges: list[dict[str, Any]],
    all_node_ids: set[str],
) -> list[str]:
    """Nodes that are never a source are exit points."""
    sources = {e["source_id"] for e in edges}
    exits = [nid for nid in all_node_ids if nid not in sources]
    return exits


def _normalise_human_node_config(config: dict[str, Any]) -> None:
    """Ensure human nodes always use ``input`` approval mode.

    Old DB records may still store ``"guard"`` or ``"gate"``; silently
    normalise them so the rest of the pipeline sees only ``"input"``. A period
    that makes no sense is dropped: such a request never expires.
    """
    config.setdefault("approval_mode", "input")
    if config["approval_mode"] != "input":
        config["approval_mode"] = "input"
    config.pop("requires_approval", None)
    config.setdefault("notification_channel", DEFAULT_CHANNEL)
    if not is_period(config.get(PERIOD_KEY)):  # a huge number could not even be stored with the question
        config.pop(PERIOD_KEY, None)


def _prepare_decision(
    node_data: dict[str, Any],
    config: dict[str, Any],
    edges: list[dict[str, Any]],
    node_id_to_name: dict[str, str],
    node_data_by_id: dict[str, dict[str, Any]],
) -> None:
    """A Decision chooses among what it is connected to, steps or the End, and routes by ``next_nodes``.

    Its edges get the condition ``next_nodes``. The steps that its config names, by id, name or graph name, become graph names.
    A decision model is told the name and the description of each step.
    """
    node_name = config["node_name"]
    targets: dict[str, dict[str, Any]] = {}
    first_plain = None  # where the old ``rules`` went when none fitted
    for edge in edges:
        if edge["source_id"] != node_data["id"]:
            continue
        step = node_data_by_id.get(edge["target_id"]) or {}
        is_end = step.get("node_type") == "end"
        graph_name = END if is_end else node_id_to_name.get(edge["target_id"])
        if graph_name is None:
            raise WorkflowCompilationError(f"'{node_name}': a Decision leads to steps or to the End, and to nothing else.")
        if not edge.get("condition"):
            first_plain = first_plain or graph_name
        edge["condition"] = "next_nodes"
        about = step.get("description") or ("Nothing more is to be done" if is_end else "")
        targets[graph_name] = {
            "description": ": ".join(text for text in (step.get("name"), about) if text),
            "names": (str(edge["target_id"]), step.get("name"), graph_name),
        }
    if len(targets) < 2:
        raise WorkflowCompilationError(f"'{node_name}': a Decision needs at least two connected steps to choose from.")

    def connected(route: Any) -> str | None:
        return next((graph_name for graph_name, target in targets.items() if route in target["names"]), None)

    def graph_name_of(route: Any, what: str) -> str:
        if not route:
            raise WorkflowCompilationError(f"'{node_name}': no step is chosen for {what}. Please choose one.")
        if chosen := connected(route):
            return chosen
        for node_id, step in node_data_by_id.items():
            if route in (node_id, step.get("name"), node_id_to_name.get(node_id)):
                name = step.get("name") or step["node_type"]
                raise WorkflowCompilationError(
                    f"'{node_name}': '{name}' is chosen for {what}, but no arrow leads to it. Draw an arrow to '{name}'.",
                )
        raise WorkflowCompilationError(f"'{node_name}': the step for {what} no longer exists. Please choose another one.")

    if config.get("router_type") == "decision":
        if fallback := config.get("low_confidence_route"):
            config["low_confidence_route"] = graph_name_of(fallback, "unsure answers")
        config["decision_targets"] = [{"name": name, "description": t["description"]} for name, t in targets.items()]
        return

    conditions, otherwise = config.get("conditions"), config.get("otherwise_route")
    if not conditions and isinstance(rules := config.get("rules"), dict):
        otherwise = otherwise or first_plain or next(iter(targets))
        conditions = [
            {"operator": "contains", "value": word, "target": connected(route) or otherwise}
            for route, word in rules.items() if str(word).strip()  # no word fits no text
        ]
    if not conditions:
        raise WorkflowCompilationError(f"'{node_name}': a Decision by rules needs at least one rule.")
    if not otherwise:
        raise WorkflowCompilationError(f"'{node_name}' does not say which step comes next otherwise, when none of its rules fits.")
    if problem := problem_with_shape(conditions):
        raise WorkflowCompilationError(f"'{node_name}': {problem}")
    for number, condition in enumerate(conditions, 1):
        if problem := problem_with_rule(condition):
            raise WorkflowCompilationError(f"'{node_name}': rule {number} {problem}")
    config["conditions"] = [{**c, "target": graph_name_of(c.get("target"), f"rule {n}")} for n, c in enumerate(conditions, 1)]
    config["otherwise_route"] = graph_name_of(otherwise, "everything else")


def _safe_graph_name(name: str, fallback: str) -> str:
    """Sanitise a node name for use as a LangGraph node key."""
    safe = name.strip().lower().replace(" ", "_").replace("-", "_")
    return safe if safe else fallback[:12]


async def _create_checkpointer():
    return await get_async_postgres_saver()
