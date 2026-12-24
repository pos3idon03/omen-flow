"""SequentialEvaluatorNode: quality gate for sequential agent chains.

Auto-injected between agents in supervisor-free sequential workflows.
Validates the preceding agent's output against its configured task
description (from prompt.task or node description) rather than
supervisor-assigned plan steps.

On pass: advances to the next node in the chain.
On fail: retries the same agent up to a configurable max, then proceeds.
"""

from typing import Any, Callable

from langchain_core.messages import AIMessage, ToolMessage

from app.features.evaluation.task_judge import validate_agent_task
from app.features.workflow.live_status import tell
from app.graph.nodes.node_utils import normalize_node_name, own_tool_results
from app.graph.state import WorkflowState
from app.utils.image_upload import MARKDOWN_IMAGE_RE, is_paid_already
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.tool_outcome import REFUSED_AGAIN, judge_was_not_content, why_not_again

logger = get_logger(__name__)

_SEQ_EVALUATOR_TAG = "_seq_evaluator"

DEFAULT_MAX_RETRIES = 2


async def create_sequential_evaluator_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that evaluates agent output in sequential flows.

    Config keys:
        agent_name: display name of the agent being evaluated
        agent_graph_name: graph-safe name used in state lookups
        task_description: the agent's configured task (from prompt.task or description)
        pii_guard_config: the guard of that agent
        max_retries: how many retries the evaluator allows before proceeding
    """
    agent_name = config.get("agent_name", "agent")
    agent_graph_name = config.get("agent_graph_name", agent_name)
    task_description = config.get("task_description", "")
    max_retries = config.get("max_retries", DEFAULT_MAX_RETRIES)
    node_name = config.get("node_name", f"_seq_eval_{agent_graph_name}")
    graph_name = config.get("graph_name", node_name)

    async def sequential_evaluator_node(state: WorkflowState) -> dict[str, Any]:
        messages = state.get("messages", [])
        retries = (state.get("sequential_eval_retries") or {}).get(agent_graph_name, 0)
        if retries >= max_retries:  # used up in an earlier round of a loop
            retries = 0
        all_feedback = state.get("agent_feedback") or {}
        feedback = (
            all_feedback.get(agent_graph_name)
            or all_feedback.get(agent_name)
            or {}
        )

        agent_output = _extract_agent_output(messages, agent_name, agent_graph_name)

        not_again = why_not_again(feedback, own_tool_results(messages, agent_name, agent_graph_name), agent_output)
        if feedback.get("outcome_unknown"):
            logger.warning("Sequential evaluator [%s]: not started again, it is not known what it did", agent_graph_name)
            return _build_pass_result(graph_name, node_name, agent_graph_name, not_checked=not_again)

        if REFUSED_AGAIN in not_again:
            logger.warning("Sequential evaluator [%s]: not started again, the provider would refuse the same request", agent_graph_name)
            return _build_pass_result(graph_name, node_name, agent_graph_name, not_checked=not_again)

        if thin := judge_was_not_content(feedback):
            logger.warning("Sequential evaluator [%s]: its judge was not content, but its tools have done their work", agent_graph_name)
            return _build_pass_result(graph_name, node_name, agent_graph_name, not_checked=f"{thin} {not_again}")

        if not task_description or not agent_output:
            logger.info(
                "Sequential evaluator [%s]: no task or output — auto-passing",
                agent_graph_name,
            )
            return _build_pass_result(graph_name, node_name, agent_graph_name)

        if _is_image_output(agent_output):
            logger.info(
                "Sequential evaluator [%s]: image output — auto-passing",
                agent_graph_name,
            )
            return _build_pass_result(graph_name, node_name, agent_graph_name)

        if (
            feedback.get("task_satisfied") is True
            and feedback.get("status") == "success"
            and feedback.get("judge_status") != "error"
        ):
            logger.info(
                "Sequential evaluator [%s]: agent internal validation passed — auto-passing",
                agent_graph_name,
            )
            return _build_pass_result(graph_name, node_name, agent_graph_name)

        tool_results = _extract_recent_tool_results(messages)
        eval_output = agent_output
        if tool_results:
            eval_output = f"{agent_output}\n\n[Tool execution results]\n{tool_results}"

        original_query = _extract_original_query(messages)

        tell("checking")
        validation = await validate_agent_task(
            task_instruction=task_description,
            agent_output=eval_output,
            tools_available=list(feedback.get("tools_available") or []),
            tools_used=list(feedback.get("tools_used") or []),
            original_query=original_query,
            node_name=f"{node_name}[{agent_name}]",
            thread_id=state.get("thread_id", ""),
            workflow_id=state.get("workflow_id", ""),
            workflow_name=state.get("workflow_name", ""),
            pii_guard_config=config.get("pii_guard_config"),
        )

        if validation.satisfied:
            logger.info(
                "Sequential evaluator [%s]: %s",
                agent_graph_name, "PASSED" if validation.checked else "goes on",
            )
            return _build_pass_result(
                graph_name, node_name, agent_graph_name, not_checked="" if validation.checked else validation.reason,
            )

        if not_again:
            logger.warning("Sequential evaluator [%s]: not started again, its tools have done their work", agent_graph_name)
            return _build_pass_result(graph_name, node_name, agent_graph_name, not_checked=f"{validation.reason} {not_again}")

        logger.info(
            "Sequential evaluator [%s]: FAILED (retry %d/%d)",
            agent_graph_name, retries + 1, max_retries,
        )
        return _build_fail_result(
            graph_name, node_name, agent_graph_name,
            retries + 1, max_retries, validation.reason,
            validation.retry_instruction,
        )

    return sequential_evaluator_node


def _build_pass_result(
    graph_name: str,
    node_name: str,
    agent_graph_name: str,
    *,
    not_checked: str = "",
) -> dict[str, Any]:
    """The run goes on. ``not_checked`` says why nobody looked at what the agent did."""
    verdict = f": {not_checked}" if not_checked else " passed."
    return {
        "evaluation_status": "pass",
        "sequential_eval_retries": {agent_graph_name: 0},
        "agent_instructions": {agent_graph_name: ""},  # in the next round of a loop it works on its own task again
        "actions": [f"{node_name}:{'not_checked' if not_checked else 'pass'}"],
        "invocations": {graph_name: 1},
        "messages": [
            AIMessage(
                content=f"[Sequential Evaluation] Agent '{agent_graph_name}'{verdict}",
                additional_kwargs={"agent": _SEQ_EVALUATOR_TAG},
            )
        ],
    }


def _build_fail_result(
    graph_name: str,
    node_name: str,
    agent_graph_name: str,
    retry_count: int,
    max_retries: int,
    reason: str,
    retry_instruction: str,
) -> dict[str, Any]:
    if retry_count <= max_retries:
        content = (
            f"[Sequential Evaluation] Agent '{agent_graph_name}' failed "
            f"(attempt {retry_count}/{max_retries}). Retrying. Reason: {reason}"
        )
    else:
        content = (
            f"[Sequential Evaluation] Agent '{agent_graph_name}' failed after "
            f"{max_retries} retries. Proceeding. Reason: {reason}"
        )

    return {
        "evaluation_status": "fail",
        "sequential_eval_retries": {agent_graph_name: retry_count},
        "agent_instructions": {agent_graph_name: retry_instruction if retry_count < max_retries else ""},
        "actions": [f"{node_name}:fail:retry_{retry_count}"],
        "invocations": {graph_name: 1},
        "messages": [
            AIMessage(
                content=content,
                additional_kwargs={"agent": _SEQ_EVALUATOR_TAG},
            )
        ],
    }


def _extract_agent_output(
    messages: list, agent_name: str, agent_graph_name: str,
) -> str:
    """Find the last AIMessage from the target agent."""
    norm_target = normalize_node_name(agent_name)
    norm_graph = normalize_node_name(agent_graph_name)

    for msg in reversed(messages):
        if not isinstance(msg, AIMessage):
            continue
        tag = (msg.additional_kwargs or {}).get("agent", "")
        if not tag:
            continue
        norm_tag = normalize_node_name(tag)
        if norm_tag in (norm_target, norm_graph):
            return extract_text_content(msg.content)

    for msg in reversed(messages):
        if not isinstance(msg, AIMessage):
            continue
        tag = (msg.additional_kwargs or {}).get("agent", "")
        if tag and tag != _SEQ_EVALUATOR_TAG:
            return extract_text_content(msg.content)

    return ""


def _extract_recent_tool_results(messages: list, max_results: int = 5) -> str:
    """Delegate to shared ``eval_utils.extract_recent_tool_results``."""
    from app.features.evaluation.eval_utils import extract_recent_tool_results
    return extract_recent_tool_results(
        messages,
        evaluator_tags=frozenset({_SEQ_EVALUATOR_TAG}),
        max_results=max_results,
    )


def _extract_original_query(messages: list) -> str:
    """Delegate to shared ``eval_utils.extract_original_query``."""
    from app.features.evaluation.eval_utils import extract_original_query
    return extract_original_query(messages)


def _is_image_output(text: str) -> bool:
    if is_paid_already(text or ""):
        return True
    if not text or not MARKDOWN_IMAGE_RE.search(text):
        return False
    stripped = MARKDOWN_IMAGE_RE.sub("", text).strip()
    return len(stripped) < 20
