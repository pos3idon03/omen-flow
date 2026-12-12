"""Structured planning schema and plan-step normalisation."""

import json
from collections import Counter
from enum import Enum
from typing import Any, List, Literal

from pydantic import BaseModel, Field, ValidationError

from app.graph.nodes.node_utils import normalize_node_name, parse_json_field
from app.utils.logger import get_logger

logger = get_logger(__name__)

INPUT_MODES: set[str] = {"full", "scoped", "prompt_only"}
_DEFAULT_INPUT_MODE = "full"
_KEPT_FIELDS = ("data", "expected_output", "input_mode")  # what a step has besides its agent, task and place


NO_STEPS = "planned:0_steps"  # the action of a supervisor that leaves the request to the writer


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
        replaces: List[int] = Field(
            default_factory=list,
            description=(
                "Only on a REPLAN: the numbers of the OPEN steps that this step "
                "stands for. [2] for step 2, kept or changed; [2, 3] when it merges "
                "steps 2 and 3; the same number on several steps when they split one. "
                "Empty list [] for a step that is new work, and in a first plan."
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
                "(modified as needed based on evaluation feedback), each with "
                "the open steps that it replaces."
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
        "replaces": list(getattr(step, "replaces", None) or []),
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
    steps = _read_steps(raw_steps, name_lookup)
    numbers = [s.get("step_number") for s in steps]
    if len(set(numbers)) < len(numbers) or any(not isinstance(n, int) or n < 1 for n in numbers):
        steps = [{**s, "step_number": place} for place, s in enumerate(steps, 1)]
    return [{k: v for k, v in s.items() if k != "replaces"} for s in _placed(steps)]


def why_unusable(raw_steps: list, plan: list[dict[str, Any]], completed: set[int]) -> str:
    """Why the app cannot tell from this new plan what becomes of each open step, for the model. Empty when it can."""
    if not raw_steps:
        return "There is no plan that can be read in your answer."
    steps = [plan_step_to_dict(s) for s in raw_steps]
    open_numbers = {i for i in range(1, len(plan) + 1) if i - 1 not in completed}
    named = {n for s in steps for n in s.get("replaces") or []}
    seen = [(*_same(s), frozenset(s.get("replaces") or [])) for s in steps]
    times = Counter(seen)

    def runs_again(old: dict[str, Any]) -> bool:
        """Whether a step is this completed one, and not an open one with the same task."""
        return any(
            (agent, task) == _same(old) and task not in {_same(plan[n - 1])[1] for n in replaces & open_numbers}
            for agent, task, replaces in seen
        )

    reasons = (
        ('No step has these open steps in "replaces"', open_numbers - named),
        ('These numbers in "replaces" are no open steps', named - open_numbers),
        ("These steps are completed and must not be in the plan", {
            i for i, s in enumerate(plan, 1) if i not in open_numbers and runs_again(s)
        }),
        ("The same step is in the plan more than once", {
            s.get("step_number", 0) for s, key in zip(steps, seen) if times[key] > 1
        }),
    )
    return " ".join(f"{text}: {', '.join(map(str, sorted(numbers)))}." for text, numbers in reasons if numbers)


def ask_about_new_work(raw_steps: list, plan: list[dict[str, Any]], completed: set[int]) -> str:
    """The question whether new work for an agent is a step that it has completed, in other words. Empty without one."""
    questions = []
    for step in map(plan_step_to_dict, raw_steps):
        done = [
            f"  Step {i}. {s.get('agent_name', '?')}: {s.get('task', '?')}\n"
            for i, s in enumerate(plan, 1) if i - 1 in completed and _same(s)[0] == _same(step)[0]
        ]
        if done and not step.get("replaces"):
            questions.append(
                f"Step {step.get('step_number', '?')} is new work. Is it one of these completed steps? Then leave it out.\n"
                f"{''.join(done)}"
            )
    return "".join(questions)


def last_answer(result: dict[str, Any]) -> str:
    """What the model answered and which fields of it were wrong, for the model. It may hold private data: not for a log."""
    answer, raw, wrong = result.get("parsed"), result.get("raw"), result.get("parsing_error")
    if answer is not None:
        said = answer.model_dump_json()
    else:
        calls = [*getattr(raw, "tool_calls", []), *getattr(raw, "invalid_tool_calls", [])]
        said = json.dumps([c["args"] for c in calls], ensure_ascii=False) if calls else str(getattr(raw, "content", ""))
    errors = wrong.errors() if isinstance(wrong, ValidationError) else []
    fields = "".join(f"Wrong in it: {'.'.join(map(str, e['loc']))}: {e['msg']}\n" for e in errors)
    return f"{fields}Your last answer was:\n{said}\n"


def details(step: dict[str, Any]) -> str:
    """The lines with what a step has besides its agent and task, where that is set."""
    data, mode = step.get("data"), _resolve_input_mode(step)
    shown = {
        "data": data if isinstance(data, str) or not data else json.dumps(data, ensure_ascii=False),
        "expected_output": step.get("expected_output"),
        "input_mode": mode if mode != _DEFAULT_INPUT_MODE else "",
    }
    return "".join(f"\n      {field}: {value}" for field, value in shown.items() if value)


def _same(step: dict[str, Any]) -> tuple[str, str]:
    return normalize_node_name(step.get("agent_name", "")), " ".join(str(step.get("task")).split())


def revised_plan(
    raw_steps: list,
    plan: list[dict[str, Any]],
    completed: set[int],
    name_lookup: dict[str, str],
) -> tuple[list[dict[str, Any]], int]:
    """The plan after a rejection, and how many of its steps are completed: those come first, as they were.

    ``raw_steps`` are the steps of the LLM that replace the open ones; ``why_unusable``
    has nothing against them. They get numbers of the app. Each waits for what the LLM
    says and for what the steps it replaces waited for: for every step that stands for
    it now. The LLM wins where that would be a circle.
    """
    done_numbers = [i + 1 for i in sorted(completed) if i < len(plan)]
    old = {n: {**plan_step_to_dict(s), "step_number": n} for n, s in enumerate(plan, 1)}
    done = _placed([old[n] for n in done_numbers])
    new = _read_steps(raw_steps, name_lookup)
    for raw, step in zip(raw_steps, new):
        replaced = set(step.get("replaces") or [])
        before = old[min(replaced)] if len(replaced) == 1 else None
        if before and _same(before) == _same(step):
            # The mode has a default, so only what the LLM has set shows whether it chose one.
            chosen = raw if isinstance(raw, dict) else raw.model_fields_set
            step.update({
                field: before[field] for field in _KEPT_FIELDS
                if before.get(field) and (not step.get(field) or field not in chosen)
            })

    # From here on a step is its index in ``steps``.
    steps = [*done, *new]
    places = range(len(done), len(steps))
    now_at = {n: [i] for i, n in enumerate(done_numbers)} | {
        n: [i for i in places if n in (steps[i].get("replaces") or [])] for n in old if n not in done_numbers
    }

    def meant(number: int, by: int) -> list[int]:
        """The steps that the LLM means with this number: its own come first, unless a completed step fits better."""
        own = [i for i in places if i != by and steps[i].get("step_number") == number]
        if number in done_numbers and not any(i < by for i in own):
            return now_at[number]
        return own or now_at.get(number, [])

    waits = [(i, j) for i in places for n in _numbers_waited_for(steps[i]) for j in meant(n, i)]
    waits += [
        (i, j) for n in old if n not in done_numbers for i in now_at[n]
        for d in _numbers_waited_for(old[n]) for j in now_at.get(d, [])
    ]
    waits_for: list[set[int]] = [set() for _ in steps]
    for i, j in waits:
        if i not in _needed_for(j, waits_for):
            waits_for[i].add(j)

    order = list(range(len(done)))
    for i in places:
        order += [j for j in sorted(_needed_for(i, waits_for), key=lambda j: (len(_needed_for(j, waits_for)), j)) if j not in order]
    place = {i: n for n, i in enumerate(order, 1)}
    revised = [
        {**steps[i], "step_number": place[i], "depends_on": sorted(place[j] for j in waits_for[i])}
        for i in order[len(done):]
    ]
    return done + [{k: v for k, v in s.items() if k != "replaces"} for s in revised], len(done)


def _needed_for(step: int, waits_for: list[set[int]]) -> set[int]:
    """This step and all that must be done before it."""
    needed, to_see = set(), [step]
    while to_see:
        i = to_see.pop()
        if i not in needed:
            needed.add(i)
            to_see.extend(waits_for[i])
    return needed


def _numbers_waited_for(step: dict[str, Any]) -> list[int]:
    waits_for = step.get("depends_on")
    return [n for n in waits_for if isinstance(n, int)] if isinstance(waits_for, list) else []


def _read_steps(raw_steps: list, name_lookup: dict[str, str]) -> list[dict[str, Any]]:
    """The steps of the LLM, with the numbers it gave them."""
    steps = [dict(plan_step_to_dict(step)) for step in raw_steps]
    for step in steps:
        safe = normalize_node_name(step.get("agent_name", ""))
        step["agent_name"] = name_lookup.get(safe, safe)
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
