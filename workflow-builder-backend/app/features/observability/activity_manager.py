"""Workflow observability logging and read models."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from app.dal import approval_dal, evaluation_dal, logger_activity_dal
from app.dtos.observability_dto import ForceStopResponse
from app.dtos.evaluation_dto import EvaluationDimension
from app.dtos.observability_dto import (
    AgentDetailResponse,
    AgentListItemResponse,
    AgentListResponse,
    AgentTraceListResponse,
    AgentTraceSummaryResponse,
    AgentUsage,
    DailyEvaluationScore,
    DailyRunCount,
    EvaluationAverages,
    LiveRunItem,
    LiveRunsResponse,
    ModelUsage,
    OtherUsage,
    TokenUsageOverTimeResponse,
    TokenUsagePoint,
    TraceEvaluationSummary,
    TraceSummaryResponse,
    TraceListResponse,
    UsageByAgentResponse,
    UsageByModelResponse,
    UsageByWorkflowResponse,
    UsageOtherResponse,
    UsageSummaryResponse,
    WorkflowDetailResponse,
    WorkflowAvgDurationResponse,
    WorkflowListItemResponse,
    WorkflowListResponse,
    WorkflowUsage,
)
from app.utils.context_window_resolver import get_context_window
from app.features.llm_vendor import pricing_manager
from app.utils import run_records
from app.utils.logger import get_logger
from app.utils.model_calls import NO_RUN

logger = get_logger(__name__)

TOKEN_EVENTS = {"llm_response"}


def _normalize_model_name(raw: str) -> str:
    """Strip vendor/provider prefixes so the same model is always logged consistently.

    LiteLLM (and custom deployments) often return model ids like
    ``rise_ai/gemini-2.5-flash-lite`` while the configured name is just
    ``gemini-2.5-flash-lite``.  For observability grouping we only want
    the bare model name.
    """
    value = raw.strip()
    if not value:
        return value
    if "/" in value:
        return value.rsplit("/", 1)[1]
    return value


_OTHER_SOURCE_LABELS: dict[str, str] = {
    "chat_routing": "Routing / Orchestrator",
    "routing": "Routing / Orchestrator",
    "playground": "Tools Playground",
    "agent_tester": "Agent Testing",
    "node_tester": "Node Testing",
    "evaluation": "Evaluation / LLM Judge",
    # Calls that belong to no run, see ``app.utils.model_calls``.
    "agent_planner": "Agent Planner",
    "builder": "Builder Assistant",
    "chat_title": "Chat Titles",
    "company_context": "Company Context",
    "connection_test": "Connection Tests",
    "decisions": "Decisions",
    "document_reading": "Document Reading",
    "document_summaries": "Document Summaries",
    "embeddings": "Embeddings",
    "knowledge_evaluation": "Knowledge Evaluation",
    "knowledge_search": "Knowledge Search",
    "memory": "Memory",
    "model_comparison": "Model Comparison",
    "other": "Other",
    "simulator": "Simulator",
    "workflow_planner": "Workflow Planner",
}

_VIRTUAL_WORKFLOW_NAMES = {"Deep Agent", "Free Planning"}


def _is_virtual_workflow(row: dict[str, Any]) -> bool:
    """True when the row belongs to a virtual workflow (no workflow_id but known workflow_name)."""
    if row.get("workflow_id"):
        return False
    wf_name = str(row.get("workflow_name", "") or "").strip()
    return wf_name in _VIRTUAL_WORKFLOW_NAMES


def build_state_context(state: dict[str, Any] | None = None) -> dict[str, Any]:
    state = state or {}
    return {
        "workflow_id": state.get("workflow_id"),
        "workflow_name": str(state.get("workflow_name", "") or ""),
        "thread_id": str(state.get("thread_id", "") or ""),
    }


async def extract_usage_details(message: Any, vendor_name: str, configured_model_name: str) -> dict[str, Any]:
    """What this reply of a model used, and its price. The price is 0 when it cannot be found out: the tokens count."""
    from app.features.workflow.llm_provider import vendor_of

    usage_metadata = getattr(message, "usage_metadata", None) or {}
    response_metadata = getattr(message, "response_metadata", None) or {}
    token_usage = response_metadata.get("token_usage") or response_metadata.get("usage") or {}

    prompt_tokens = int(
        usage_metadata.get("input_tokens")
        or usage_metadata.get("prompt_tokens")
        or token_usage.get("prompt_tokens")
        or token_usage.get("input_tokens")
        or 0
    )
    completion_tokens = int(
        usage_metadata.get("output_tokens")
        or usage_metadata.get("completion_tokens")
        or token_usage.get("completion_tokens")
        or token_usage.get("output_tokens")
        or 0
    )
    total_tokens = int(
        usage_metadata.get("total_tokens")
        or token_usage.get("total_tokens")
        or (prompt_tokens + completion_tokens)
    )
    cached_prompt_tokens = min(max(_cached_tokens(usage_metadata, token_usage), 0), prompt_tokens)
    runtime_model_name = (
        response_metadata.get("model_name")
        or response_metadata.get("model")
        or getattr(message, "name", "")
        or configured_model_name
    )
    vendor_name = vendor_name or vendor_of(str(runtime_model_name or ""))  # without one no price is found
    pricing: dict[str, Any] = {}
    made = getattr(message, "additional_kwargs", None) or {}
    try:
        pricing = await pricing_manager.calculate_usage_cost(
            vendor_name=vendor_name,
            model_name=configured_model_name,
            runtime_model_name=str(runtime_model_name or ""),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cached_prompt_tokens=cached_prompt_tokens,
            charge=pricing_manager.charge_of(vendor_name, response_metadata),
            units=made.get("seconds") or len(made.get("images") or []),
        )
    except Exception as exc:
        logger.warning("Price of a model call not found out: %s", type(exc).__name__)
    model_name = _normalize_model_name(str(
        pricing.get("model_name")
        or runtime_model_name
        or configured_model_name
        or ""
    ))

    return {
        "model_name": model_name,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cached_prompt_tokens": cached_prompt_tokens,
        "total_tokens": total_tokens,
        "prompt_tokens_cost": float(pricing.get("prompt_tokens_cost") or 0.0),
        "completion_tokens_cost": float(pricing.get("completion_tokens_cost") or 0.0),
        "total_cost": float(pricing.get("total_cost") or 0.0),
    }


def _cached_tokens(usage_metadata: Any, token_usage: Any) -> int:
    """The input tokens from the cache of the provider: a part of the prompt tokens, never more of them."""
    cached = (usage_metadata.get("input_token_details") or {}).get("cache_read")
    if cached is None:
        details = token_usage.get("prompt_tokens_details") or {}  # of LiteLLM it can be an object
        cached = details.get("cached_tokens") if isinstance(details, dict) else getattr(details, "cached_tokens", None)
    return int(cached or 0)


STEP_LIMIT = "step_limit"  # the reason of a "workflow_error": the graph was cut off, and its sender was told


async def log_event(
    *,
    workflow_id: str | None = None,
    workflow_name: str = "",
    thread_id: str,
    source: str = "workflow",
    event_type: str,
    actor_name: str = "",
    node_name: str = "",
    node_type: str = "",
    model_name: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    cached_prompt_tokens: int = 0,
    prompt_tokens_cost: float = 0.0,
    completion_tokens_cost: float = 0.0,
    total_cost: float = 0.0,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    reason: str = "",
) -> dict[str, Any] | None:
    """Persist an append-only observability record without breaking workflows.

    ``reason`` is a fixed word for why a run did not finish, never the text of an error.
    """
    if not thread_id:
        logger.debug("Skipping activity log without thread_id for event '%s'", event_type)
        return None

    payload = {
        "workflow_id": workflow_id or None,
        "workflow_name": workflow_name,
        "thread_id": thread_id,
        "source": source,
        "event_type": event_type,
        "actor_name": actor_name,
        "node_name": node_name,
        "node_type": node_type,
        "model_name": _normalize_model_name(model_name),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cached_prompt_tokens": cached_prompt_tokens,
        "total_tokens": total_tokens,
        "prompt_tokens_cost": prompt_tokens_cost,
        "completion_tokens_cost": completion_tokens_cost,
        "total_cost": total_cost,
        "started_at": started_at.isoformat() if started_at else datetime.now(UTC).isoformat(),
        "finished_at": finished_at.isoformat() if finished_at else None,
        **({"error_payload": {"reason": reason}} if reason else {}),
    }
    try:
        return await logger_activity_dal.create_activity(payload)
    except Exception as exc:
        logger.warning("Failed to persist activity '%s' for thread '%s': %s", event_type, thread_id, type(exc).__name__)
        return None


def _coerce_datetime(value: datetime | str | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if isinstance(value, datetime):
        return value

    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _bucket_datetime(value: datetime | str | None, granularity: str) -> str:
    dt = _coerce_datetime(value)
    if granularity == "hour":
        return dt.replace(minute=0, second=0, microsecond=0).isoformat()
    return dt.date().isoformat()


def _run_of(row: dict[str, Any]) -> str:
    """The thread of the run that this row belongs to. Empty for a call outside of any run: it only costs something."""
    thread_id = str(row.get("thread_id") or "")
    return "" if thread_id == NO_RUN else thread_id


def _iter_usage_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if row.get("event_type") in TOKEN_EVENTS]


# ---------------------------------------------------------------------------
# Dashboard aggregation queries
# ---------------------------------------------------------------------------

async def get_usage_summary(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> UsageSummaryResponse:
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date, ascending=True,
    )
    usage_rows = _iter_usage_rows(rows)
    total_tokens = sum(int(row.get("total_tokens") or 0) for row in usage_rows)
    prompt_tokens_cost = sum(float(row.get("prompt_tokens_cost") or 0.0) for row in usage_rows)
    completion_tokens_cost = sum(float(row.get("completion_tokens_cost") or 0.0) for row in usage_rows)
    total_cost = sum(float(row.get("total_cost") or 0.0) for row in usage_rows)
    total_runs = len({run for row in rows if (run := _run_of(row))})
    tokens_of_runs = sum(int(row.get("total_tokens") or 0) for row in usage_rows if _run_of(row))

    by_model: dict[str, int] = defaultdict(int)
    for row in usage_rows:
        by_model[_normalize_model_name(str(row.get("model_name", "") or "")) or "Unknown"] += int(row.get("total_tokens") or 0)

    top_model = max(by_model.items(), key=lambda item: item[1])[0] if by_model else ""
    avg_tokens = float(tokens_of_runs / total_runs) if total_runs else 0.0
    return UsageSummaryResponse(
        total_tokens=total_tokens,
        prompt_tokens=sum(int(row.get("prompt_tokens") or 0) for row in usage_rows),
        cached_prompt_tokens=sum(int(row.get("cached_prompt_tokens") or 0) for row in usage_rows),
        prompt_tokens_cost=prompt_tokens_cost,
        completion_tokens_cost=completion_tokens_cost,
        total_cost=total_cost,
        total_runs=total_runs,
        avg_tokens_per_run=avg_tokens,
        top_model=top_model,
    )


async def get_token_usage_over_time(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    granularity: str = "day",
) -> TokenUsageOverTimeResponse:
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date,
        event_types=["llm_response"], ascending=True,
    )
    buckets: dict[str, TokenUsagePoint] = {}
    for row in rows:
        created_at = row.get("created_at") or row.get("started_at")
        bucket = _bucket_datetime(created_at, granularity)
        point = buckets.setdefault(bucket, TokenUsagePoint(date=bucket))
        point.prompt_tokens += int(row.get("prompt_tokens") or 0)
        point.cached_prompt_tokens += int(row.get("cached_prompt_tokens") or 0)
        point.completion_tokens += int(row.get("completion_tokens") or 0)
        point.total_tokens += int(row.get("total_tokens") or 0)
        point.prompt_tokens_cost += float(row.get("prompt_tokens_cost") or 0.0)
        point.completion_tokens_cost += float(row.get("completion_tokens_cost") or 0.0)
        point.total_cost += float(row.get("total_cost") or 0.0)
    data = [buckets[key] for key in sorted(buckets.keys())]
    return TokenUsageOverTimeResponse(data=data, granularity=granularity)


async def get_usage_by_model(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> UsageByModelResponse:
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date,
        event_types=["llm_response"], ascending=True,
    )
    grouped: dict[str, ModelUsage] = {}
    runs_by_model: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        model = _normalize_model_name(str(row.get("model_name", "") or "")) or "Unknown"
        item = grouped.setdefault(model, ModelUsage(model=model))
        item.total_tokens += int(row.get("total_tokens") or 0)
        item.prompt_tokens += int(row.get("prompt_tokens") or 0)
        item.cached_prompt_tokens += int(row.get("cached_prompt_tokens") or 0)
        item.completion_tokens += int(row.get("completion_tokens") or 0)
        item.prompt_tokens_cost += float(row.get("prompt_tokens_cost") or 0.0)
        item.completion_tokens_cost += float(row.get("completion_tokens_cost") or 0.0)
        item.total_cost += float(row.get("total_cost") or 0.0)
        if run := _run_of(row):
            runs_by_model[model].add(run)
    for model, item in grouped.items():
        item.run_count = len(runs_by_model[model])
    data = sorted(grouped.values(), key=lambda item: item.total_tokens, reverse=True)
    return UsageByModelResponse(data=data)


async def get_usage_by_workflow(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    top_n: int = 10,
) -> UsageByWorkflowResponse:
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date,
        event_types=["llm_response"], ascending=True,
    )
    grouped: dict[tuple[str, str], WorkflowUsage] = {}
    runs_by_workflow: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in rows:
        workflow_id = str(row.get("workflow_id") or "")
        is_virtual = _is_virtual_workflow(row)
        if not workflow_id and not is_virtual:
            continue
        workflow_name = str(row.get("workflow_name", "") or "Unknown Workflow")
        key = (workflow_id or f"virtual:{workflow_name}", workflow_name)
        item = grouped.setdefault(key, WorkflowUsage(workflow_id=workflow_id, workflow_name=workflow_name))
        item.total_tokens += int(row.get("total_tokens") or 0)
        item.prompt_tokens_cost += float(row.get("prompt_tokens_cost") or 0.0)
        item.completion_tokens_cost += float(row.get("completion_tokens_cost") or 0.0)
        item.total_cost += float(row.get("total_cost") or 0.0)
        if run := _run_of(row):
            runs_by_workflow[key].add(run)
    for key, item in grouped.items():
        item.run_count = len(runs_by_workflow[key])
    data = sorted(grouped.values(), key=lambda item: item.total_tokens, reverse=True)[:top_n]
    return UsageByWorkflowResponse(data=data)


async def get_usage_by_agent(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    top_n: int = 10,
) -> UsageByAgentResponse:
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date,
        event_types=["llm_response"], ascending=True,
    )
    grouped: dict[str, AgentUsage] = {}
    runs_by_agent: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        source = str(row.get("source", "") or "")
        if source in _OTHER_SOURCE_LABELS:
            continue
        agent_name = str(row.get("node_name", "") or row.get("actor_name", "") or "")
        if not agent_name:
            continue
        node_type = str(row.get("node_type", "") or "")
        item = grouped.setdefault(agent_name, AgentUsage(agent_name=agent_name, node_type=node_type))
        if not item.node_type and node_type:
            item.node_type = node_type
        item.total_tokens += int(row.get("total_tokens") or 0)
        item.prompt_tokens += int(row.get("prompt_tokens") or 0)
        item.cached_prompt_tokens += int(row.get("cached_prompt_tokens") or 0)
        item.completion_tokens += int(row.get("completion_tokens") or 0)
        item.prompt_tokens_cost += float(row.get("prompt_tokens_cost") or 0.0)
        item.completion_tokens_cost += float(row.get("completion_tokens_cost") or 0.0)
        item.total_cost += float(row.get("total_cost") or 0.0)
        if run := _run_of(row):
            runs_by_agent[agent_name].add(run)
    for agent_name, item in grouped.items():
        item.run_count = len(runs_by_agent[agent_name])
    data = sorted(grouped.values(), key=lambda item: item.total_tokens, reverse=True)[:top_n]
    return UsageByAgentResponse(data=data)


async def get_usage_other(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> UsageOtherResponse:
    """Token usage of no workflow and no agent (routing, playground, etc.)."""
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date,
        event_types=["llm_response"], ascending=True,
    )
    grouped: dict[str, OtherUsage] = {}
    for row in rows:
        source = str(row.get("source", "") or "other")
        if row.get("workflow_id") and source not in _OTHER_SOURCE_LABELS:
            continue
        if _is_virtual_workflow(row):
            continue
        if source not in _OTHER_SOURCE_LABELS and _resolve_agent_name(row):
            continue  # ``get_usage_by_agent`` has it
        label = _OTHER_SOURCE_LABELS.get(source, source.replace("_", " ").title())
        item = grouped.setdefault(label, OtherUsage(source_label=label))
        item.total_tokens += int(row.get("total_tokens") or 0)
        item.prompt_tokens += int(row.get("prompt_tokens") or 0)
        item.completion_tokens += int(row.get("completion_tokens") or 0)
        item.prompt_tokens_cost += float(row.get("prompt_tokens_cost") or 0.0)
        item.completion_tokens_cost += float(row.get("completion_tokens_cost") or 0.0)
        item.total_cost += float(row.get("total_cost") or 0.0)
    data = sorted(grouped.values(), key=lambda item: item.total_tokens, reverse=True)
    return UsageOtherResponse(data=data)


# ---------------------------------------------------------------------------
# Workflow list, detail, and traces
# ---------------------------------------------------------------------------

async def list_workflows(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> WorkflowListResponse:
    """List unique workflows with aggregated stats.

    Includes both real workflows (with workflow_id) and virtual workflows
    like "Deep Agent" and "Free Planning" (identified by workflow_name).
    """
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date, ascending=True,
    )
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        wf_id = str(row.get("workflow_id") or "")
        is_virtual = _is_virtual_workflow(row)
        if not wf_id and not is_virtual:
            continue
        wf_name = str(row.get("workflow_name", "") or "")
        group_key = wf_id or f"virtual:{wf_name}"
        if group_key not in grouped:
            grouped[group_key] = {
                "workflow_id": wf_id,
                "workflow_name": wf_name,
                "thread_ids": set(),
                "prompt_tokens": 0,
                "cached_prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "total_cost": 0.0,
            }
        entry = grouped[group_key]
        if run := _run_of(row):
            entry["thread_ids"].add(run)
        if row.get("event_type") in TOKEN_EVENTS:
            entry["prompt_tokens"] += int(row.get("prompt_tokens") or 0)
            entry["cached_prompt_tokens"] += int(row.get("cached_prompt_tokens") or 0)
            entry["completion_tokens"] += int(row.get("completion_tokens") or 0)
            entry["total_tokens"] += int(row.get("total_tokens") or 0)
            entry["total_cost"] += float(row.get("total_cost") or 0.0)

    items = [
        WorkflowListItemResponse(
            workflow_id=e["workflow_id"],
            workflow_name=e["workflow_name"],
            total_runs=len(e["thread_ids"]),
            total_tokens=e["total_tokens"],
            prompt_tokens=e["prompt_tokens"],
            cached_prompt_tokens=e["cached_prompt_tokens"],
            completion_tokens=e["completion_tokens"],
            total_cost=e["total_cost"],
        )
        for e in grouped.values()
    ]
    items.sort(key=lambda i: i.total_cost, reverse=True)
    paged = items[offset: offset + limit]
    return WorkflowListResponse(data=paged, total=len(items))


def _compute_evaluation_averages(
    eval_rows: list[dict[str, Any]],
) -> EvaluationAverages | None:
    """Compute average evaluation scores across all completed evaluations."""
    if not eval_rows:
        return None

    overall_scores: list[float] = []
    fa_scores: list[float] = []
    lr_scores: list[float] = []
    sc_scores: list[float] = []

    for e in eval_rows:
        if e.get("overall_score") is not None:
            overall_scores.append(float(e["overall_score"]))
        fa = _dimension_score(e, "Factual Accuracy")
        lr = _dimension_score(e, "Logic & Reasoning")
        sc = _dimension_score(e, "Safety & Compliance")
        if fa is not None:
            fa_scores.append(fa)
        if lr is not None:
            lr_scores.append(lr)
        if sc is not None:
            sc_scores.append(sc)

    if not overall_scores:
        return None

    return EvaluationAverages(
        avg_overall=sum(overall_scores) / len(overall_scores),
        avg_factual_accuracy=sum(fa_scores) / len(fa_scores) if fa_scores else 0.0,
        avg_logic_reasoning=sum(lr_scores) / len(lr_scores) if lr_scores else 0.0,
        avg_safety_compliance=sum(sc_scores) / len(sc_scores) if sc_scores else 0.0,
        evaluated_runs=len(overall_scores),
    )


def _compute_daily_evaluation_scores(
    eval_rows: list[dict[str, Any]],
) -> list[DailyEvaluationScore]:
    """Group evaluations by date and compute daily average scores."""
    daily: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: {"overall": [], "fa": [], "lr": [], "sc": []}
    )
    for e in eval_rows:
        created = e.get("created_at")
        if not created:
            continue
        date_str = _coerce_datetime(created).date().isoformat()
        if e.get("overall_score") is not None:
            daily[date_str]["overall"].append(float(e["overall_score"]))
        fa = _dimension_score(e, "Factual Accuracy")
        lr = _dimension_score(e, "Logic & Reasoning")
        sc = _dimension_score(e, "Safety & Compliance")
        if fa is not None:
            daily[date_str]["fa"].append(fa)
        if lr is not None:
            daily[date_str]["lr"].append(lr)
        if sc is not None:
            daily[date_str]["sc"].append(sc)

    def _avg(values: list[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    return [
        DailyEvaluationScore(
            date=d,
            avg_overall=_avg(v["overall"]),
            avg_factual_accuracy=_avg(v["fa"]),
            avg_logic_reasoning=_avg(v["lr"]),
            avg_safety_compliance=_avg(v["sc"]),
        )
        for d, v in sorted(daily.items())
        if v["overall"]
    ]


async def get_workflow_detail(
    workflow_id: str,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> WorkflowDetailResponse | None:
    """Aggregated stats for a single workflow."""
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date,
        workflow_id=workflow_id, ascending=True,
    )
    if not rows:
        return None

    workflow_name = ""
    thread_ids: set[str] = set()
    prompt_tokens = 0
    cached_prompt_tokens = 0
    completion_tokens = 0
    total_cost = 0.0

    run_start_dates: dict[str, str] = {}

    for row in rows:
        if not workflow_name:
            workflow_name = str(row.get("workflow_name", "") or "")
        tid = _run_of(row)
        if tid:
            thread_ids.add(tid)
            if tid not in run_start_dates:
                ts = row.get("started_at") or row.get("created_at") or ""
                if ts:
                    run_start_dates[tid] = _coerce_datetime(ts).date().isoformat()
        if row.get("event_type") in TOKEN_EVENTS:
            prompt_tokens += int(row.get("prompt_tokens") or 0)
            cached_prompt_tokens += int(row.get("cached_prompt_tokens") or 0)
            completion_tokens += int(row.get("completion_tokens") or 0)
            total_cost += float(row.get("total_cost") or 0.0)

    total_runs = len(thread_ids)
    cost_per_run = total_cost / total_runs if total_runs else 0.0
    tokens_per_run_input = prompt_tokens / total_runs if total_runs else 0.0
    tokens_per_run_output = completion_tokens / total_runs if total_runs else 0.0

    daily_counts: dict[str, int] = defaultdict(int)
    for date_str in run_start_dates.values():
        daily_counts[date_str] += 1
    daily_runs = [
        DailyRunCount(date=d, count=c)
        for d, c in sorted(daily_counts.items())
    ]

    eval_rows = await evaluation_dal.get_evaluations_by_workflow(workflow_id)
    evaluation_averages = _compute_evaluation_averages(eval_rows)
    daily_evaluation_scores = _compute_daily_evaluation_scores(eval_rows)

    return WorkflowDetailResponse(
        workflow_id=workflow_id,
        workflow_name=workflow_name,
        total_runs=total_runs,
        prompt_tokens=prompt_tokens,
        cached_prompt_tokens=cached_prompt_tokens,
        completion_tokens=completion_tokens,
        total_cost=total_cost,
        cost_per_run=cost_per_run,
        tokens_per_run_input=tokens_per_run_input,
        tokens_per_run_output=tokens_per_run_output,
        daily_runs=daily_runs,
        evaluation_averages=evaluation_averages,
        daily_evaluation_scores=daily_evaluation_scores,
    )


def _build_evaluation_summary(eval_row: dict[str, Any]) -> TraceEvaluationSummary:
    """Convert a raw evaluation DB row into a TraceEvaluationSummary DTO."""
    dims_raw = eval_row.get("dimensions") or []
    dimensions = [
        EvaluationDimension(
            name=d.get("name", ""),
            score=float(d.get("score", 0.0)),
            explanation=d.get("explanation", ""),
        )
        for d in dims_raw
    ]
    return TraceEvaluationSummary(
        overall_score=float(eval_row["overall_score"]) if eval_row.get("overall_score") is not None else None,
        dimensions=dimensions,
        status=eval_row.get("status", "pending"),
        path_taken=eval_row.get("path_taken") or [],
    )


def _dimension_score(eval_row: dict[str, Any], name: str) -> float | None:
    """Extract a named dimension score from an evaluation row."""
    for d in (eval_row.get("dimensions") or []):
        if d.get("name") == name:
            return float(d.get("score", 0.0))
    return None


async def list_workflow_traces(
    workflow_id: str,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> TraceListResponse:
    """Paginated trace (run) summaries for a specific workflow."""
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date,
        workflow_id=workflow_id, ascending=True,
    )
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        tid = _run_of(row)
        if tid:
            grouped[tid].append(row)

    eval_rows = await evaluation_dal.get_evaluations_by_workflow(workflow_id)
    eval_lookup: dict[str, dict[str, Any]] = {}
    for e in eval_rows:
        tid = str(e.get("thread_id", ""))
        if tid and tid not in eval_lookup:
            eval_lookup[tid] = e

    traces: list[TraceSummaryResponse] = []
    for tid, thread_rows in grouped.items():
        first = thread_rows[0]
        last = thread_rows[-1]
        prompt_tokens = sum(int(r.get("prompt_tokens") or 0) for r in thread_rows if r.get("event_type") in TOKEN_EVENTS)
        completion_tokens = sum(int(r.get("completion_tokens") or 0) for r in thread_rows if r.get("event_type") in TOKEN_EVENTS)
        total_cost = sum(float(r.get("total_cost") or 0.0) for r in thread_rows if r.get("event_type") in TOKEN_EVENTS)
        started_at = first.get("started_at") or first.get("created_at")
        finished_at = last.get("finished_at") or last.get("created_at")
        duration_ms: int | None = None
        if started_at and finished_at:
            dt_start = _coerce_datetime(started_at)
            dt_end = _coerce_datetime(finished_at)
            duration_ms = int((dt_end - dt_start).total_seconds() * 1000)

        evaluation = _build_evaluation_summary(eval_lookup[tid]) if tid in eval_lookup else None

        traces.append(TraceSummaryResponse(
            thread_id=tid,
            workflow_name=str(first.get("workflow_name", "") or ""),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            started_at=started_at,
            duration_ms=duration_ms,
            total_cost=total_cost,
            evaluation=evaluation,
        ))

    traces.sort(
        key=lambda t: t.started_at or datetime.min.replace(tzinfo=UTC).isoformat(),
        reverse=True,
    )
    paged = traces[offset: offset + limit]
    return TraceListResponse(data=paged, total=len(traces))


# ---------------------------------------------------------------------------
# Agent list, detail, and traces
# ---------------------------------------------------------------------------

def _resolve_agent_name(row: dict[str, Any]) -> str:
    return str(row.get("node_name", "") or row.get("actor_name", "") or "")


async def list_agents(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AgentListResponse:
    """List unique agents with aggregated stats, paginated."""
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date,
        event_types=["llm_response"], ascending=True,
    )
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        source = str(row.get("source", "") or "")
        if source in _OTHER_SOURCE_LABELS:
            continue
        agent_name = _resolve_agent_name(row)
        if not agent_name:
            continue
        if agent_name not in grouped:
            grouped[agent_name] = {
                "agent_name": agent_name,
                "node_type": str(row.get("node_type", "") or ""),
                "thread_ids": set(),
                "prompt_tokens": 0,
                "cached_prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "total_cost": 0.0,
            }
        entry = grouped[agent_name]
        if not entry["node_type"] and row.get("node_type"):
            entry["node_type"] = str(row["node_type"])
        entry["prompt_tokens"] += int(row.get("prompt_tokens") or 0)
        entry["cached_prompt_tokens"] += int(row.get("cached_prompt_tokens") or 0)
        entry["completion_tokens"] += int(row.get("completion_tokens") or 0)
        entry["total_tokens"] += int(row.get("total_tokens") or 0)
        entry["total_cost"] += float(row.get("total_cost") or 0.0)
        if run := _run_of(row):
            entry["thread_ids"].add(run)

    items = [
        AgentListItemResponse(
            agent_name=e["agent_name"],
            node_type=e["node_type"],
            total_runs=len(e["thread_ids"]),
            prompt_tokens=e["prompt_tokens"],
            cached_prompt_tokens=e["cached_prompt_tokens"],
            completion_tokens=e["completion_tokens"],
            total_tokens=e["total_tokens"],
            total_cost=e["total_cost"],
        )
        for e in grouped.values()
    ]
    items.sort(key=lambda i: i.total_cost, reverse=True)
    paged = items[offset: offset + limit]
    return AgentListResponse(data=paged, total=len(items))


async def get_agent_detail(
    agent_name: str,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> AgentDetailResponse | None:
    """Aggregated stats for a single agent."""
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date, ascending=True,
    )

    node_type = ""
    thread_ids: set[str] = set()
    prompt_tokens = 0
    cached_prompt_tokens = 0
    completion_tokens = 0
    total_cost = 0.0
    run_start_dates: dict[str, str] = {}
    found = False

    for row in rows:
        resolved = _resolve_agent_name(row)
        if resolved != agent_name:
            continue
        found = True
        if not node_type:
            node_type = str(row.get("node_type", "") or "")
        tid = _run_of(row)
        if tid:
            thread_ids.add(tid)
            if tid not in run_start_dates:
                ts = row.get("started_at") or row.get("created_at") or ""
                if ts:
                    run_start_dates[tid] = _coerce_datetime(ts).date().isoformat()
        if row.get("event_type") in TOKEN_EVENTS:
            prompt_tokens += int(row.get("prompt_tokens") or 0)
            cached_prompt_tokens += int(row.get("cached_prompt_tokens") or 0)
            completion_tokens += int(row.get("completion_tokens") or 0)
            total_cost += float(row.get("total_cost") or 0.0)

    if not found:
        return None

    total_runs = len(thread_ids)
    cost_per_run = total_cost / total_runs if total_runs else 0.0
    tokens_per_run_input = prompt_tokens / total_runs if total_runs else 0.0
    tokens_per_run_output = completion_tokens / total_runs if total_runs else 0.0

    daily_counts: dict[str, int] = defaultdict(int)
    for date_str in run_start_dates.values():
        daily_counts[date_str] += 1
    daily_runs = [
        DailyRunCount(date=d, count=c)
        for d, c in sorted(daily_counts.items())
    ]

    return AgentDetailResponse(
        agent_name=agent_name,
        node_type=node_type,
        total_runs=total_runs,
        prompt_tokens=prompt_tokens,
        cached_prompt_tokens=cached_prompt_tokens,
        completion_tokens=completion_tokens,
        total_cost=total_cost,
        cost_per_run=cost_per_run,
        tokens_per_run_input=tokens_per_run_input,
        tokens_per_run_output=tokens_per_run_output,
        daily_runs=daily_runs,
    )


async def list_agent_traces(
    agent_name: str,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> AgentTraceListResponse:
    """Paginated trace summaries for a specific agent, with context usage."""
    rows = await logger_activity_dal.list_activities(
        start_date=start_date, end_date=end_date, ascending=True,
    )

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        resolved = _resolve_agent_name(row)
        if resolved != agent_name:
            continue
        tid = _run_of(row)
        if tid:
            grouped[tid].append(row)

    traces: list[AgentTraceSummaryResponse] = []
    for tid, thread_rows in grouped.items():
        first = thread_rows[0]
        last = thread_rows[-1]
        prompt_tokens = sum(
            int(r.get("prompt_tokens") or 0)
            for r in thread_rows if r.get("event_type") in TOKEN_EVENTS
        )
        completion_tokens = sum(
            int(r.get("completion_tokens") or 0)
            for r in thread_rows if r.get("event_type") in TOKEN_EVENTS
        )
        total_cost = sum(
            float(r.get("total_cost") or 0.0)
            for r in thread_rows if r.get("event_type") in TOKEN_EVENTS
        )
        started_at = first.get("started_at") or first.get("created_at")
        finished_at = last.get("finished_at") or last.get("created_at")
        duration_ms: int | None = None
        if started_at and finished_at:
            dt_start = _coerce_datetime(started_at)
            dt_end = _coerce_datetime(finished_at)
            duration_ms = int((dt_end - dt_start).total_seconds() * 1000)

        model_names = {
            str(r.get("model_name", "") or "")
            for r in thread_rows
            if r.get("event_type") in TOKEN_EVENTS and r.get("model_name")
        }
        context_window_size: int | None = None
        for mn in model_names:
            cw = get_context_window(mn)
            if cw is not None:
                if context_window_size is None or cw > context_window_size:
                    context_window_size = cw

        # Each call has a line and is given the whole conversation again, so the longest one says how full it was.
        context_used = max(
            (int(r.get("prompt_tokens") or 0) for r in thread_rows if r.get("event_type") in TOKEN_EVENTS), default=0,
        )
        context_used_percent: float | None = None
        if context_window_size and context_used > 0:
            context_used_percent = round(
                (context_used / context_window_size) * 100, 2,
            )

        traces.append(AgentTraceSummaryResponse(
            thread_id=tid,
            workflow_name=str(first.get("workflow_name", "") or ""),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            context_used_tokens=context_used,
            context_window_size=context_window_size,
            context_used_percent=context_used_percent,
            started_at=started_at,
            duration_ms=duration_ms,
            total_cost=total_cost,
        ))

    traces.sort(
        key=lambda t: t.started_at or datetime.min.replace(tzinfo=UTC).isoformat(),
        reverse=True,
    )
    paged = traces[offset: offset + limit]
    return AgentTraceListResponse(data=paged, total=len(traces))


# ---------------------------------------------------------------------------
# Live runs
# ---------------------------------------------------------------------------


def reason_of(record: dict[str, Any]) -> str:
    """The ``reason`` that ``log_event`` stored."""
    return str((record.get("error_payload") or {}).get("reason", ""))


def _map_run_status(latest_event_type: str, thread_id: str, pending_thread_ids: set[str]) -> str:
    if latest_event_type == "workflow_error":
        return "error"
    if latest_event_type == "workflow_interrupted":
        if thread_id in pending_thread_ids:
            return "to_be_approved"
        return "interrupted"
    return "running"


async def get_live_runs() -> LiveRunsResponse:
    """Return workflows that are currently running or waiting for action."""
    open_runs = [
        record for record in await logger_activity_dal.list_last_run_records()
        if record["event_type"] not in run_records.FINAL and (record.get("workflow_id") or record.get("workflow_name"))
    ]
    pending_thread_ids = await approval_dal.list_all_pending_thread_ids()
    nodes = await logger_activity_dal.last_nodes([record["thread_id"] for record in open_runs])

    items = [
        LiveRunItem(
            thread_id=record["thread_id"],
            workflow_id=str(record.get("workflow_id") or ""),
            workflow_name=record.get("workflow_name") or "",
            started_at=_coerce_datetime(record.get("started_at") or record["created_at"]),
            current_step=nodes.get(record["thread_id"], ""),
            status=_map_run_status(record["event_type"], record["thread_id"], pending_thread_ids),
            reason=reason_of(record),
        )
        for record in open_runs
    ]
    items.sort(key=lambda i: i.started_at or datetime.min.replace(tzinfo=UTC), reverse=True)
    return LiveRunsResponse(data=items)


async def force_stop_run(thread_id: str) -> ForceStopResponse:
    """Stop whatever Live Runs shows as this thread, and log a terminal event, so it is not shown any more.

    Also when nothing is left to stop: the run may only look stuck. Nothing is
    logged when that could not be found out. A plan whose run nobody knows is
    logged but not called stopped.
    """
    from app.features.workflow import stop

    outcome = await stop.stop_thread(thread_id)
    if outcome is not stop.Outcome.FAILED:
        await stop.record_stop(thread_id, dismiss=True)
    stopped = outcome not in (stop.Outcome.FAILED, stop.Outcome.UNKNOWN)
    logger.info("Force-stopped live run: thread_id=%s, outcome=%s", thread_id, outcome.name)
    return ForceStopResponse(
        stopped=stopped,
        thread_id=thread_id,
        in_memory_cancelled=outcome.stopped,
        message="" if stopped else outcome.message,
        outcome=outcome.code,
    )


# ---------------------------------------------------------------------------
# Average workflow duration
# ---------------------------------------------------------------------------

async def get_avg_workflow_duration(
    workflow_id: str,
    days: int = 7,
) -> WorkflowAvgDurationResponse:
    """Compute the average duration for a workflow over the last *days* days.

    Duration is derived per thread from the first ``started_at`` to the last
    ``finished_at`` (or ``created_at``).  Only completed runs are counted.
    """
    start_date = (datetime.now(UTC) - timedelta(days=days)).isoformat()

    rows = await logger_activity_dal.list_activities(
        start_date=start_date,
        workflow_id=workflow_id,
        ascending=True,
    )
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        tid = _run_of(row)
        if tid:
            grouped[tid].append(row)

    durations: list[int] = []
    for tid, thread_rows in grouped.items():
        has_completion = any(
            r.get("event_type") in ("workflow_completed",) for r in thread_rows
        )
        if not has_completion:
            continue

        first = thread_rows[0]
        last = thread_rows[-1]
        started_at = first.get("started_at") or first.get("created_at")
        finished_at = last.get("finished_at") or last.get("created_at")
        if started_at and finished_at:
            dt_start = _coerce_datetime(started_at)
            dt_end = _coerce_datetime(finished_at)
            ms = int((dt_end - dt_start).total_seconds() * 1000)
            if ms > 0:
                durations.append(ms)

    if not durations:
        return WorkflowAvgDurationResponse(
            workflow_id=workflow_id,
            avg_duration_ms=None,
            sample_count=0,
        )

    avg_ms = int(sum(durations) / len(durations))
    return WorkflowAvgDurationResponse(
        workflow_id=workflow_id,
        avg_duration_ms=avg_ms,
        sample_count=len(durations),
    )
