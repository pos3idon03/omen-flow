"""EvaluatorNode: quality gate that validates agent output against the plan step.

Runs after every worker agent execution. Compares the agent's output against
the task description from the supervisor's plan and decides whether to
advance (pass) or trigger a replan (fail).

Uses the existing ``task_judge`` infrastructure for the actual LLM-based
validation. This node is auto-injected at compile time and is invisible
to the user.
"""

import re
from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.features.evaluation.eval_utils import detect_successful_task_completion
from app.features.evaluation.task_judge import validate_agent_task
from app.features.workflow.agent_text import WRITTEN, since_request
from app.graph.nodes.node_utils import handoff_of, normalize_node_name, steps_at_work
from app.utils.tool_classifier import is_write_tool
from app.graph.state import (
    WorkflowState,
    get_active_steps,
    get_completed_steps,
    get_plan_version,
    make_active_steps,
    make_completed_steps,
)
from app.utils.image_upload import MARKDOWN_IMAGE_RE, NOT_STORED
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)

_EVALUATOR_AGENT_TAG = "_evaluator"

_GENERATED_IMAGE_URL_LINE_RE = re.compile(
    r"Generated Image URL:\s*https?://[^\s]+",
)
_GEMINI_ARTIFACT_RE = re.compile(
    r"\{['\"]type['\"]:\s*['\"](?:thinking|reasoning)['\"],\s*['\"](?:thinking|reasoning)['\"]:\s*\w+\}",
)


_SKIPPED_JUDGE_REASONS = (
    "image_generation_output",
)


def _is_skipped_judge_reason(reason: str) -> bool:
    """Return True when the task-judge was bypassed rather than genuinely run."""
    if not reason:
        return False
    return reason.strip() in _SKIPPED_JUDGE_REASONS


def _is_image_generation_output(text: str) -> bool:
    """Return True when the output is primarily uploaded image markdown links.

    Mirrors the check in ``validation.py`` so the evaluator also skips
    LLM-based judgement for visual content the text judge cannot assess.

    Requires at least one real ``![…](url)`` markdown image link to be
    present — short text without any image links (e.g. a placeholder like
    ``[Image URL]``) is NOT treated as successful image output.

    An image that was generated but not stored counts too: another try would
    pay for it again.
    """
    if not text:
        return False
    if NOT_STORED in text:
        return True
    if not MARKDOWN_IMAGE_RE.search(text):
        return False
    stripped = MARKDOWN_IMAGE_RE.sub("", text)
    stripped = _GENERATED_IMAGE_URL_LINE_RE.sub("", stripped)
    stripped = _GEMINI_ARTIFACT_RE.sub("", stripped).strip()
    return len(stripped) < 20


async def create_evaluator_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that evaluates agent output(s) from the current batch.

    Supports both single-agent and parallel-batch evaluation.  When
    ``active_steps`` contains multiple indices the evaluator validates
    each agent independently and produces a combined result.
    """
    node_name = config.get("node_name", "_evaluator")
    graph_name = config.get("graph_name", node_name)
    agent_guards = config.get("agent_guards") or {}

    async def evaluator_node(state: WorkflowState) -> dict[str, Any]:
        plan = state.get("plan") or []
        messages = state.get("messages", [])
        feedback = state.get("agent_feedback") or {}
        active = sorted(steps_at_work(state).values())
        already_completed = get_completed_steps(state)
        plan_version = get_plan_version(state)

        # Backward compat: fall back to step_index when active_steps is empty
        if not get_active_steps(state):
            step_index = state.get("step_index", 0)
            if step_index < len(plan):
                active = [step_index]
            else:
                return _build_batch_pass_result(
                    [], plan, graph_name, node_name, already_completed,
                    plan_version=plan_version,
                    reasons=["No active steps — auto-pass"],
                )

        original_query = _extract_original_query(messages)

        passed_indices: list[int] = []
        passed_reasons: list[str] = []
        unchecked: set[int] = set()
        failed_indices: list[int] = []
        failed_contexts: list[str] = []
        rejections: dict[int, str] = {}

        for step_idx in active:
            step = plan[step_idx]
            task_description = step.get("task", "")
            expected_agent = step.get("agent_name", "")

            agent_output = _extract_last_agent_output(messages, expected_agent)
            agent_fb = (
                feedback.get(expected_agent)
                or _feedback_by_normalized_name(feedback, expected_agent)
                or {}
            )
            tools_available = list(agent_fb.get("tools_available") or [])
            tools_used = list(agent_fb.get("tools_used") or [])

            if not task_description or not agent_output:
                logger.info(
                    "Evaluator: no task or output for step %d — auto-passing",
                    step_idx,
                )
                passed_indices.append(step_idx)
                passed_reasons.append("No task description or agent output — auto-pass")
                continue

            judge_reason = agent_fb.get("task_judge_reason", "")
            agent_judge_status = agent_fb.get("judge_status", "evaluated")
            judge_was_real = (
                agent_fb.get("task_satisfied") is True
                and agent_fb.get("status") == "success"
                and agent_judge_status == "evaluated"
                and not _is_skipped_judge_reason(judge_reason)
            )

            if judge_was_real:
                if tools_available and not tools_used:
                    logger.info(
                        "Evaluator: step %d auto-passing — agent internal "
                        "validation passed (tools available but unused; agent "
                        "judge already verified this is acceptable)",
                        step_idx,
                    )
                else:
                    logger.info(
                        "Evaluator: step %d auto-passing — agent internal validation passed",
                        step_idx,
                    )
                passed_indices.append(step_idx)
                passed_reasons.append("Agent internal task validation already passed.")
                continue

            if _is_image_generation_output(agent_output):
                logger.info(
                    "Evaluator: step %d auto-passing — image-generation output",
                    step_idx,
                )
                passed_indices.append(step_idx)
                passed_reasons.append("Image-generation output; text evaluation bypassed.")
                continue

            own_results = _own_tool_results(messages, expected_agent)
            tool_completion = None
            if agent_fb.get("status") != "failure":
                tool_completion = detect_successful_task_completion(
                    own_results, evaluator_tags=frozenset({_EVALUATOR_AGENT_TAG}),
                )
            if tool_completion:
                logger.info(
                    "Evaluator: step %d auto-passing — %s",
                    step_idx, tool_completion,
                )
                passed_indices.append(step_idx)
                passed_reasons.append(
                    f"Write/communication tool confirmed success: {tool_completion}"
                )
                continue

            tool_results = _extract_recent_tool_results(own_results)
            if tool_results:
                agent_output = (
                    f"{agent_output}\n\n"
                    f"[Tool execution results]\n{tool_results}"
                )

            plan_context = _build_plan_context(plan, step_idx)
            validation = await validate_agent_task(
                task_instruction=task_description,
                agent_output=agent_output,
                tools_available=tools_available,
                tools_used=tools_used,
                original_query=original_query,
                node_name=f"{node_name}[{expected_agent}]",
                thread_id=state.get("thread_id", ""),
                workflow_id=state.get("workflow_id", ""),
                workflow_name=state.get("workflow_name", ""),
                plan_context=plan_context,
                pii_guard_config=agent_guards.get(normalize_node_name(expected_agent)),
            )

            if validation.satisfied:
                logger.info(
                    "Evaluator: step %d %s",
                    step_idx, "PASSED" if validation.checked else "goes on",
                )
                if not validation.checked:
                    unchecked.add(step_idx)
                passed_indices.append(step_idx)
                passed_reasons.append(validation.reason)
            else:
                fb_status = agent_fb.get("status", "")
                fb_tools_used = agent_fb.get("tools_used") or []
                has_write_tools_used = any(
                    is_write_tool(t) for t in fb_tools_used
                )
                if fb_status == "success" and has_write_tools_used:
                    logger.warning(
                        "Evaluator: step %d judge said FAIL but agent used "
                        "write/communication tools with status=success — "
                        "demoting to PASS to prevent duplicate side-effects",
                        step_idx,
                    )
                    passed_indices.append(step_idx)
                    passed_reasons.append(
                        f"Judge disagreed but write tools already executed "
                        f"(soft-pass to prevent duplicates): {validation.reason}"
                    )
                    continue

                logger.info("Evaluator: step %d FAILED", step_idx)
                replan_ctx = (
                    f"Step {step_idx + 1} (agent: {expected_agent}) failed.\n"
                    f"Reason: {validation.reason}\n"
                )
                if validation.retry_instruction:
                    replan_ctx += f"Suggested retry: {validation.retry_instruction}\n"
                failed_indices.append(step_idx)
                failed_contexts.append(replan_ctx)
                rejections[step_idx] = " ".join(filter(None, (validation.reason, validation.retry_instruction)))

        # Each step keeps its own result: the feedback of an agent is that of its last step.
        # One that was rejected keeps why: its agent is told when the step stays in the plan.
        plan = [
            {**step, "output": handoff_of(_feedback_by_normalized_name(feedback, step.get("agent_name", "")))}
            if i in passed_indices else {**step, "rejection": rejections[i]} if i in rejections else step
            for i, step in enumerate(plan)
        ]

        if failed_indices:
            return _build_batch_fail_result(
                passed_indices, failed_indices, failed_contexts,
                graph_name, node_name, already_completed,
                plan_version=plan_version, unchecked=unchecked,
            ) | {"plan": plan}

        return _build_batch_pass_result(
            passed_indices, plan, graph_name, node_name,
            already_completed, plan_version=plan_version,
            reasons=passed_reasons, unchecked=unchecked,
        ) | {"plan": plan}

    return evaluator_node


def _goes_on(node_name: str, indices: list[int], unchecked: set[int]) -> list[str]:
    """The actions for the steps after which the run goes on."""
    return [f"{node_name}:{'not_checked' if idx in unchecked else 'pass'}:step_{idx}" for idx in indices]


def _build_batch_pass_result(
    passed_indices: list[int],
    plan: list[dict[str, Any]],
    graph_name: str,
    node_name: str,
    already_completed: set[int],
    *,
    plan_version: int = 0,
    reasons: list[str],
    unchecked: set[int] = frozenset(),
) -> dict[str, Any]:
    new_completed = sorted(already_completed | set(passed_indices))
    max_index = max(passed_indices) + 1 if passed_indices else len(plan)

    eval_msgs = [
        AIMessage(
            content=f"[Evaluation] Step {idx + 1}{'' if idx in unchecked else ' passed.'} {reason}",
            additional_kwargs={"agent": _EVALUATOR_AGENT_TAG},
        )
        for idx, reason in zip(passed_indices, reasons)
    ]

    return {
        "evaluation_status": "pass",
        "step_index": max_index,
        "completed_steps": make_completed_steps(plan_version, new_completed),
        "active_steps": make_active_steps(plan_version, []),
        "replan_context": "",
        "actions": _goes_on(node_name, passed_indices, unchecked),
        "invocations": {graph_name: 1},
        "messages": eval_msgs,
    }


def _build_batch_fail_result(
    passed_indices: list[int],
    failed_indices: list[int],
    failed_contexts: list[str],
    graph_name: str,
    node_name: str,
    already_completed: set[int],
    *,
    plan_version: int = 0,
    unchecked: set[int] = frozenset(),
) -> dict[str, Any]:
    new_completed = sorted(already_completed | set(passed_indices))
    combined_replan = "\n".join(failed_contexts)

    eval_msgs: list[AIMessage] = []
    for idx in passed_indices:
        eval_msgs.append(AIMessage(
            content=f"[Evaluation] Step {idx + 1} {'was not checked' if idx in unchecked else 'passed'}.",
            additional_kwargs={"agent": _EVALUATOR_AGENT_TAG},
        ))
    for idx, ctx in zip(failed_indices, failed_contexts):
        eval_msgs.append(AIMessage(
            content=f"[Evaluation] Step {idx + 1} failed. {ctx.splitlines()[0]} Triggering replan.",
            additional_kwargs={"agent": _EVALUATOR_AGENT_TAG},
        ))

    first_failed = failed_indices[0] if failed_indices else 0

    return {
        "evaluation_status": "fail",
        "step_index": first_failed,
        "completed_steps": make_completed_steps(plan_version, new_completed),
        "active_steps": make_active_steps(plan_version, []),
        "replan_context": combined_replan,
        "actions": (
            _goes_on(node_name, passed_indices, unchecked)
            + [f"{node_name}:fail:step_{idx}" for idx in failed_indices]
        ),
        "invocations": {graph_name: 1},
        "messages": eval_msgs,
    }


def _build_plan_context(plan: list[dict[str, Any]], current_step_index: int) -> str:
    """Delegate to shared ``eval_utils.build_plan_context``."""
    from app.features.evaluation.eval_utils import build_plan_context
    return build_plan_context(plan, current_step_index)


def _extract_last_agent_output(messages: list, agent_name: str) -> str:
    """Walk messages in reverse to find the last AIMessage from the target agent.

    Compares both the raw ``agent_name`` and its normalised form to handle
    the ``node_name`` / ``graph_name`` mismatch (e.g. "Health Checker" vs
    "health_checker").

    Fallback strategy (evaluated in order):
    1. Exact / normalised agent-name match anywhere in the message list.
    2. Any AI message (tagged or untagged) appearing *after* the last
       evaluator message — these belong to the current step's agent.
    3. Last non-evaluator tagged AI message (legacy fallback).
    """
    norm_target = normalize_node_name(agent_name)

    for msg in reversed(messages):
        if not isinstance(msg, AIMessage):
            continue
        msg_agent = (msg.additional_kwargs or {}).get("agent", "")
        if msg_agent and (
            msg_agent == agent_name
            or normalize_node_name(msg_agent) == norm_target
        ):
            return extract_text_content(msg.content)

    last_eval_idx = -1
    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if isinstance(msg, AIMessage):
            tag = (msg.additional_kwargs or {}).get("agent", "")
            if tag == _EVALUATOR_AGENT_TAG:
                last_eval_idx = idx
                break

    for msg in reversed(messages[last_eval_idx + 1:]):
        if not isinstance(msg, AIMessage):
            continue
        content = getattr(msg, "content", None)
        if not content:
            continue
        text = extract_text_content(content)
        if text.strip() and text.strip() != "\u200b":
            return text

    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and getattr(msg, "content", None):
            agent_tag = (msg.additional_kwargs or {}).get("agent", "")
            if agent_tag and agent_tag != _EVALUATOR_AGENT_TAG:
                return extract_text_content(msg.content)

    return ""


def _own_tool_results(messages: list, agent_name: str) -> list:
    """The tool results of this agent, and the evaluator's messages between them.

    A result belongs to the agent that spoke last before it. The id of a call does
    not tell: agents that work at the same time can use the same one. A run that was
    cut off has no message of the evaluator, so what came before this run is left out:
    an earlier request, and earlier files of the same one.
    """
    target, author, own = normalize_node_name(agent_name), "", []
    for msg in since_request(messages):
        if isinstance(msg, HumanMessage) and WRITTEN in msg.additional_kwargs:
            author, own = "", []
        if isinstance(msg, AIMessage):
            author = (msg.additional_kwargs or {}).get("agent", "")
        if author == _EVALUATOR_AGENT_TAG or (isinstance(msg, ToolMessage) and normalize_node_name(author) == target):
            own.append(msg)
    return own


def _feedback_by_normalized_name(
    feedback: dict[str, Any],
    target: str,
) -> dict[str, Any] | None:
    """Fuzzy lookup in the feedback dict using normalized names."""
    norm_target = normalize_node_name(target)
    for key, value in feedback.items():
        if normalize_node_name(key) == norm_target:
            return value
    return None


def _extract_recent_tool_results(messages: list, max_results: int = 5) -> str:
    """Delegate to shared ``eval_utils.extract_recent_tool_results``."""
    from app.features.evaluation.eval_utils import extract_recent_tool_results
    return extract_recent_tool_results(
        messages,
        evaluator_tags=frozenset({_EVALUATOR_AGENT_TAG}),
        max_results=max_results,
    )


def _extract_original_query(messages: list) -> str:
    """Delegate to shared ``eval_utils.extract_original_query``."""
    from app.features.evaluation.eval_utils import extract_original_query
    return extract_original_query(messages)
