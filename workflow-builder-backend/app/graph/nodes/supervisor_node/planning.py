"""Structured planning schema and plan-step normalisation."""

from difflib import SequenceMatcher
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


def normalize_plan_steps(
    raw_steps: list,
    name_lookup: dict[str, str],
) -> list[dict[str, Any]]:
    """Convert LLM plan steps to normalised dicts with resolved agent names, numbered from 1.

    Validates ``depends_on`` references: a step may only depend on steps
    with a lower step_number (no forward / circular references).  Invalid
    references are silently dropped.
    """
    return _placed(_read_steps(raw_steps, name_lookup), {})


def revised_plan(
    raw_steps: list,
    plan: list[dict[str, Any]],
    completed: set[int],
    name_lookup: dict[str, str],
    node_name: str = "supervisor",
) -> tuple[list[dict[str, Any]], int]:
    """The plan after a rejection, and how many of its steps are completed: those come first, as they were.

    ``raw_steps`` is what the LLM gave: only the steps that are left, with the numbers
    they had or numbered from 1, or the whole plan once more. Steps that are done are
    not repeated. Open steps of agents it left out are put back at the end; without
    ``raw_steps`` these are all open steps.
    """
    places = {i + 1: n for n, i in enumerate(sorted(i for i in completed if i < len(plan)), 1)}
    old = [{**plan_step_to_dict(s), "step_number": n} for n, s in enumerate(plan, 1)]
    done = _placed([s for s in old if s["step_number"] in places], {})
    left = [s for s in old if s["step_number"] not in places]

    given = _read_steps(raw_steps, name_lookup)
    new = [s for s in given if not _is_repeated(s, old, places)]
    if len(new) < len(given):
        logger.info("Supervisor '%s': %d step(s) of the new plan are done already", node_name, len(given) - len(new))
    new = _placed(new, places)

    agents = {normalize_node_name(s["agent_name"]): s["step_number"] for s in new}  # the last step of each
    missing = [s for s in left if normalize_node_name(s["agent_name"]) not in agents]
    if missing:
        logger.info("Supervisor '%s': %d open step(s) were left out, put back into the plan", node_name, len(missing))
    replaced = {
        s["step_number"]: agents[normalize_node_name(s["agent_name"])] for s in left if s not in missing
    }
    missing = _placed(missing, {**places, **replaced}, first=len(done) + len(new) + 1)
    if new:
        for step in missing:
            step["depends_on"] = step["depends_on"] or [new[-1]["step_number"]]
    return done + new + missing, len(done)


def _read_steps(raw_steps: list, name_lookup: dict[str, str]) -> list[dict[str, Any]]:
    """The steps of the LLM, with the numbers it gave them. Their places, when these cannot be its numbers."""
    steps = [dict(plan_step_to_dict(step)) for step in raw_steps]
    numbers = [s.get("step_number") for s in steps]
    if len(set(numbers)) < len(numbers) or any(not isinstance(n, int) or n < 1 for n in numbers):
        numbers = range(1, len(steps) + 1)
    for number, step in zip(numbers, steps):
        safe = normalize_node_name(step.get("agent_name", ""))
        step.update(step_number=number, agent_name=name_lookup.get(safe, safe))
        if isinstance(step.get("data"), str):
            step["data"] = parse_json_field(step["data"], {})
    return steps


def _placed(
    steps: list[dict[str, Any]], known: dict[int, int], first: int | None = None,
) -> list[dict[str, Any]]:
    """The steps with the numbers of their places, from ``first`` on, also where they wait for each other.

    ``known`` has the places of the steps before them. A step waits for no step that comes later.
    """
    places, placed = dict(known), []
    for place, step in enumerate(steps, first or len(known) + 1):
        waits_for = step.get("depends_on")
        waits_for = waits_for if isinstance(waits_for, list) else []
        placed.append({
            **step, "step_number": place,
            "depends_on": [places[n] for n in waits_for if isinstance(n, int) and n in places],
        })
        places[step["step_number"]] = place
    return placed


def _is_repeated(step: dict[str, Any], plan: list[dict[str, Any]], completed: dict[int, int]) -> bool:
    """Whether this new step is the completed one with its number.

    Not when it has another agent, or a task that is more like an open step of that
    agent: then the LLM has numbered the steps that are left from 1.
    """
    if step["step_number"] not in completed:
        return False

    def likeness(other: dict[str, Any]) -> float:
        return SequenceMatcher(None, str(step.get("task"))[:500], str(other.get("task"))[:500]).ratio()

    agent = normalize_node_name(step["agent_name"])
    before = plan[step["step_number"] - 1]
    return normalize_node_name(before["agent_name"]) == agent and not any(
        likeness(s) > likeness(before) for s in plan
        if s["step_number"] not in completed and normalize_node_name(s["agent_name"]) == agent
    )
