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
_NUMBER_COUNTS = 0.2  # as much as this difference in the likeness of two tasks, which is from 0 to 1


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
    return _placed(_read_steps(raw_steps, name_lookup))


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
    not repeated. An open step that no step of it stands for (see ``_replacements``) is
    put back: at the end, or before the first step that needs it. Without ``raw_steps``
    these are all open steps.
    """
    places = {i + 1: n for n, i in enumerate(sorted(i for i in completed if i < len(plan)), 1)}
    old = [{**plan_step_to_dict(s), "step_number": n} for n, s in enumerate(plan, 1)]
    done = _placed([s for s in old if s["step_number"] in places])
    left = [s for s in old if s["step_number"] not in places]

    given = _read_steps(raw_steps, name_lookup)
    new = [s for s in given if not _is_repeated(s, old, places)]
    if len(new) < len(given):
        logger.info("Supervisor '%s': %d step(s) of the new plan are done already", node_name, len(given) - len(new))
    given_numbers = {s["step_number"] for s in new}
    # Numbers from 1 may count the steps that are left, unless the model has shown that it counts the whole plan.
    in_plan_numbers = len(new) < len(given) or 1 not in given_numbers
    replaced = _replacements(new, left, in_plan_numbers)
    missing = [s for s in left if s["step_number"] not in replaced]
    if missing:
        logger.info("Supervisor '%s': %d open step(s) were left out, put back into the plan", node_name, len(missing))

    # From here on a step is its index in ``steps``, which ``now_at`` has for each number of the old plan.
    steps = [*done, *new, *missing]
    back = {s["step_number"]: i for i, s in enumerate(missing, len(done) + len(new))}
    now_at = {**{n: p - 1 for n, p in places.items()}, **{n: len(done) + i for n, i in replaced.items()}, **back}
    stands_for = {i: old[n - 1] for n, i in replaced.items()}
    waits_for: list[list[int]] = [[] for _ in done]
    known = {n: i for n, i in now_at.items() if n in places or n not in given_numbers}
    for i, step in enumerate(new):
        needs = [known[n] for n in _numbers_waited_for(step) if n in known]
        needs += [back[n] for n in _numbers_waited_for(stands_for.get(i, {})) if n in back]  # the model has left it out
        waits_for.append(list(dict.fromkeys(needs)))
        known[step["step_number"]] = len(done) + i
    waits_for += [[now_at[n] for n in _numbers_waited_for(step) if n in now_at] for step in missing]

    order = _ordered(waits_for)
    place = {i: n for n, i in enumerate(order, 1)}
    last_new = place[len(done) + len(new) - 1] if new else 0
    revised = list(done)
    for i in order[len(done):]:
        depends_on = [place[j] for j in waits_for[i] if place[j] < place[i]]
        if i in back.values() and not depends_on and 0 < last_new < place[i]:
            depends_on = [last_new]
        revised.append({**steps[i], "step_number": place[i], "depends_on": depends_on})
    return revised, len(done)


def _replacements(new: list[dict[str, Any]], left: list[dict[str, Any]], in_plan_numbers: bool) -> dict[int, int]:
    """For each open step that a new one stands for: its number, and the index of that new step.

    A new step stands for at most one open step of its agent: the one with the task
    that is most like its own. ``in_plan_numbers`` says that its number is one of the
    old plan, which then counts too. When another new step is more like that one, it
    stands for none: a step that was divided into two must not hide an open one.
    """
    def fit(s: dict[str, Any], o: dict[str, Any]) -> tuple[bool, float]:
        """The same task fits best. Else the number decides between tasks that are about as much alike."""
        same_number = in_plan_numbers and s["step_number"] == o["step_number"]
        return s.get("task") == o.get("task"), _likeness(s, o) + (_NUMBER_COUNTS if same_number else 0)

    pairs = [
        (fit(s, o), i, o["step_number"]) for i, s in enumerate(new) for o in left
        if normalize_node_name(s["agent_name"]) == normalize_node_name(o["agent_name"])
    ]
    best = {i: max(fits for fits, j, _ in pairs if j == i) for _, i, _ in pairs}
    replaced: dict[int, int] = {}
    for fits, i, number in sorted(pairs, key=lambda pair: pair[0], reverse=True):  # in their order when equal
        if fits == best[i] and number not in replaced and i not in replaced.values():
            replaced[number] = i
    return replaced


def _numbers_waited_for(step: dict[str, Any]) -> list[int]:
    waits_for = step.get("depends_on")
    return [n for n in waits_for if isinstance(n, int)] if isinstance(waits_for, list) else []


def _ordered(waits_for: list[list[int]]) -> list[int]:
    """The steps in this order, but each one after those it waits for. One that waits for itself in a circle does not."""
    order: list[int] = []
    begun: set[int] = set()

    def add(i: int) -> None:
        if i not in begun:
            begun.add(i)
            for j in waits_for[i]:
                add(j)
            order.append(i)

    for i in range(len(waits_for)):
        add(i)
    return order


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


def _placed(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The steps with the numbers of their places, also where they wait for each other. None waits for a later one."""
    places, placed = {}, []
    for place, step in enumerate(steps, 1):
        placed.append({
            **step, "step_number": place,
            "depends_on": [places[n] for n in _numbers_waited_for(step) if n in places],
        })
        places[step["step_number"]] = place
    return placed


def _likeness(step: dict[str, Any], other: dict[str, Any]) -> float:
    return SequenceMatcher(None, str(step.get("task"))[:500], str(other.get("task"))[:500]).ratio()


def _is_repeated(step: dict[str, Any], plan: list[dict[str, Any]], completed: dict[int, int]) -> bool:
    """Whether this new step is the completed one with its number.

    Not when it has another agent, or a task that is more like an open step of that
    agent: then the LLM has numbered the steps that are left from 1.
    """
    if step["step_number"] not in completed:
        return False

    agent = normalize_node_name(step["agent_name"])
    before = plan[step["step_number"] - 1]
    return normalize_node_name(before["agent_name"]) == agent and not any(
        _likeness(step, s) > _likeness(step, before) for s in plan
        if s["step_number"] not in completed and normalize_node_name(s["agent_name"]) == agent
    )
