"""Structured planning schema and plan-step normalisation."""

from enum import Enum
from typing import Any, List, Literal

from pydantic import BaseModel, Field

from app.graph.nodes.node_utils import normalize_node_name, parse_json_field
from app.utils.logger import get_logger

logger = get_logger(__name__)

INPUT_MODES: set[str] = {"full", "scoped", "prompt_only"}
_DEFAULT_INPUT_MODE = "full"


NO_STEPS = "planned:0_steps"  # the action of a supervisor that leaves the request to the writer


class UnusablePlanError(ValueError):
    """The model answered, but not with a plan."""


def build_routing_schema(agent_names: list[str]) -> type[BaseModel]:
    """Build a PlanDecision Pydantic model for Plan-and-Execute mode.

    The supervisor always produces a structured plan on first invocation
    and can replan on subsequent invocations when the evaluator reports
    failure.  The dynamic Enum restricts agent names in plan steps.
    """
    agent_enum = Enum("AgentName", {n: n for n in agent_names}) if agent_names else Enum("AgentName", {"__none__": "__none__"})

    class PlanStep(BaseModel):
        step_number: int = Field(..., description="1-based sequential step number.")
        agent_name: agent_enum = Field(  # type: ignore[valid-type]
            ..., description="The agent to execute this step.",
        )
        task: str = Field(
            ...,
            description=(
                "Specific, actionable task description for the agent. "
                "Include ALL data the agent needs (URLs, IDs, values, parameters). "
                "Agents do NOT see conversation history."
            ),
        )
        expected_output: str = Field(
            default="",
            description="Brief description of what the agent should produce.",
        )
        data: str = Field(
            default="{}",
            description=(
                "JSON object of structured key-value data the agent needs. "
                "IMPORTANT: when a prior step produces output that this step "
                "needs (e.g. extracted URLs, IDs, computed values), include "
                "those outputs here. "
                'Example: {"urls": ["https://...", "https://..."], '
                '"customer_id": "C-123"}. '
                'Empty object "{}" when not needed.'
            ),
        )
        depends_on: List[int] = Field(
            default_factory=list,
            description=(
                "List of step_number values this step depends on. "
                "The step will NOT execute until ALL listed steps have "
                "completed successfully. Steps whose dependencies are all "
                "satisfied run in PARALLEL. Use an empty list [] for steps "
                "that can start immediately (e.g. first steps, independent "
                "branches). Example: [1] means 'wait for step 1'; [1, 3] "
                "means 'wait for both step 1 AND step 3'."
            ),
        )
        input_mode: Literal["full", "scoped", "prompt_only"] = Field(
            default="full",
            description=(
                "Controls how much context the agent receives. "
                '"full" — agent sees conversation history, user messages, '
                "feedback summaries, task, and data. Use for first-step "
                "agents or those that need the original user request. "
                '"scoped" — agent sees only its own prior messages (on '
                "re-dispatch), task, data, and cross-agent feedback. Use "
                "for downstream agents operating on derived data. "
                '"prompt_only" — agent receives ONLY the task text and '
                "structured data. No conversation history, no cross-agent "
                "feedback, no prior messages. Use for image generation, "
                "code execution from a spec, notification dispatch, or any "
                "agent that should operate on a clean, minimal input."
            ),
        )

    class PlanDecision(BaseModel):
        model_config = {"json_schema_extra": {"additionalProperties": False}}

        analysis: str = Field(..., description="1-2 sentences: what is done, what is needed next.")
        plan: List[PlanStep] = Field(
            ...,
            description=(
                "COMPLETE list of ALL plan steps to execute. Each step assigns "
                "an agent with a specific task and declares its dependencies "
                "via depends_on. Steps whose dependencies are satisfied run "
                "in parallel; steps with unmet dependencies wait. On first "
                "call, provide the FULL end-to-end plan covering every agent "
                "needed. On replan, provide only the REMAINING steps "
                "(modified as needed based on evaluation feedback)."
            ),
        )
        clarification_question: str = Field(
            default="",
            description="Question for user when critical info is missing. Empty string when not applicable.",
        )

    return PlanDecision


def _resolve_input_mode(step: Any) -> str:
    """Resolve input_mode from a step object or dict, with backward compat.

    If the step carries the legacy ``include_source_context`` boolean but no
    ``input_mode``, map ``True`` -> ``"full"`` and ``False`` -> ``"scoped"``.
    """
    mode = (
        step.get("input_mode") if isinstance(step, dict)
        else getattr(step, "input_mode", None)
    )
    if mode and mode in INPUT_MODES:
        return mode

    legacy = (
        step.get("include_source_context") if isinstance(step, dict)
        else getattr(step, "include_source_context", None)
    )
    if legacy is not None:
        return "full" if legacy else "scoped"

    return _DEFAULT_INPUT_MODE


def plan_step_to_dict(step: Any) -> dict[str, Any]:
    """Convert a PlanStep (or dict) to a plain dict for JSON serialisation."""
    if isinstance(step, dict):
        return step
    raw_deps = getattr(step, "depends_on", None)
    depends_on = list(raw_deps) if raw_deps else []
    return {
        "step_number": getattr(step, "step_number", 0),
        "agent_name": (
            step.agent_name.value
            if hasattr(getattr(step, "agent_name", None), "value")
            else str(getattr(step, "agent_name", ""))
        ),
        "task": getattr(step, "task", ""),
        "expected_output": getattr(step, "expected_output", ""),
        "data": parse_json_field(getattr(step, "data", "{}"), {}),
        "depends_on": depends_on,
        "input_mode": _resolve_input_mode(step),
    }


def backfill_missing_replan_steps(
    new_steps: list[dict[str, Any]],
    original_plan: list[dict[str, Any]],
    completed_indices: set[int],
    node_name: str = "supervisor",
) -> list[dict[str, Any]]:
    """Re-inject remaining original-plan steps the LLM omitted during replan.

    When the evaluator rejects a step and the supervisor replans, the LLM
    often only retries the failed step but forgets to include downstream
    steps (e.g. image creation, email sending).  This function detects
    missing steps by comparing agent names in the new plan against the
    remaining (non-completed) steps from the original plan, then appends
    any that are absent.

    Dependency references in backfilled steps are adjusted so they point
    at the correct step numbers in the merged plan.
    """
    if not original_plan or not new_steps:
        return new_steps

    remaining_original = [
        (i, step) for i, step in enumerate(original_plan)
        if i not in completed_indices
    ]
    if not remaining_original:
        return new_steps

    new_agent_names = {
        normalize_node_name(s.get("agent_name", ""))
        for s in new_steps
    }

    missing: list[dict[str, Any]] = []
    for orig_idx, orig_step in remaining_original:
        orig_agent = normalize_node_name(orig_step.get("agent_name", ""))
        if orig_agent not in new_agent_names:
            backfill_step = dict(orig_step)
            missing.append(backfill_step)

    if not missing:
        return new_steps

    logger.info(
        "Supervisor '%s': replan backfill — LLM omitted %d step(s): %s. "
        "Re-injecting from original plan.",
        node_name,
        len(missing),
        ", ".join(s.get("agent_name", "?") for s in missing),
    )

    merged = list(new_steps) + missing

    existing_agents_to_step: dict[str, int] = {}
    for i, s in enumerate(merged):
        agent = normalize_node_name(s.get("agent_name", ""))
        existing_agents_to_step[agent] = i + 1

    for step in merged[len(new_steps):]:
        old_deps = step.get("depends_on") or []
        if old_deps:
            new_deps = []
            for dep_num in old_deps:
                dep_idx = dep_num - 1
                if dep_idx < len(original_plan):
                    dep_agent = normalize_node_name(
                        original_plan[dep_idx].get("agent_name", "")
                    )
                    mapped = existing_agents_to_step.get(dep_agent)
                    if mapped is not None:
                        new_deps.append(mapped)
            step["depends_on"] = new_deps if new_deps else []
        if not step.get("depends_on"):
            last_new_step = len(new_steps)
            step["depends_on"] = [last_new_step]

    return merged


def normalize_plan_steps(
    raw_steps: list,
    name_lookup: dict[str, str],
) -> list[dict[str, Any]]:
    """Convert LLM plan steps to normalised dicts with resolved agent names.

    Validates ``depends_on`` references: a step may only depend on steps
    with a lower step_number (no forward / circular references).  Invalid
    references are silently dropped.
    """
    result: list[dict[str, Any]] = []
    for i, step in enumerate(raw_steps):
        d = plan_step_to_dict(step)
        raw_name = d.get("agent_name", "")
        safe = normalize_node_name(raw_name)
        resolved = name_lookup.get(safe, safe)
        d["agent_name"] = resolved
        d["step_number"] = i + 1
        if isinstance(d.get("data"), str):
            d["data"] = parse_json_field(d["data"], {})

        raw_deps = d.get("depends_on")
        if raw_deps and isinstance(raw_deps, list):
            d["depends_on"] = [
                dep for dep in raw_deps
                if isinstance(dep, int) and 1 <= dep <= i
            ]
        else:
            d["depends_on"] = []

        result.append(d)
    return result
