"""The check of an agent's answer against its task, and the second attempt when it fails."""

import re
from typing import Any

from langchain_core.messages import AIMessage

from app.features.evaluation.task_judge import validate_agent_task
from app.features.observability import activity_manager
from app.features.workflow.agent_text import answer_in, best_answer, is_failed_text, is_incomplete, mark_parts, plain
from app.features.workflow.live_status import tell
from app.graph.nodes.node_utils import normalize_node_name, steps_at_work
from app.utils.errors import is_refused
from app.utils.image_upload import MARKDOWN_IMAGE_RE, is_paid_already
from app.utils.llm_content import extract_text_content
from app.utils.llm_compat import without_thinking_marks
from app.utils.logger import get_logger
from app.utils.tool_outcome import WRITES_DONE, writes_by_outcome

from .attempts import second_attempt, tools_called
from .cut_off import steps_before
from .modes import AgentWork, run_mode

logger = get_logger(__name__)

from app.features.evaluation.task_judge import TaskValidationResult


def _override_failopen_result(
    result: TaskValidationResult,
    task_instruction: str,
    tools_available: list[str],
) -> TaskValidationResult:
    """Replace a fail-open pass with a proper failure when tools went unused."""
    tool_list = ", ".join(tools_available[:5])
    return TaskValidationResult(
        satisfied=False,
        reason=(
            f"Task judge could not validate ({result.reason}), and no tools "
            f"were actually invoked despite tools being available."
        ),
        retry_instruction=(
            f"You MUST actually call the appropriate tools to complete this task. "
            f"Do NOT describe what you would do — invoke the tool directly. "
            f"Available tools: {tool_list}. "
            f"Original task: {task_instruction[:500]}"
        ),
    )


_GENERATED_IMAGE_URL_LINE_RE = re.compile(
    r"Generated Image URL:\s*https?://[^\s]+",
)


def _is_image_generation_output(text: str) -> bool:
    """Return True when the output is primarily uploaded image markdown links.

    The text-based task judge cannot evaluate visual content, so image-
    generation outputs (produced by ``extract_and_upload_images``) should
    bypass validation to avoid spurious retries.

    Also strips blocks of thinking that were written into the text.

    Requires at least one real ``![…](url)`` markdown image link to be
    present — short text without any image links (e.g. a placeholder like
    ``[Image URL]``) is NOT treated as successful image output.

    One that is paid, or may be, although nobody can see it counts too: another
    try would pay for it again.
    """
    if not text:
        return False
    if is_paid_already(text):
        return True
    if not MARKDOWN_IMAGE_RE.search(text):
        return False
    stripped = MARKDOWN_IMAGE_RE.sub("", text)
    stripped = _GENERATED_IMAGE_URL_LINE_RE.sub("", stripped)
    stripped = without_thinking_marks(stripped).strip()
    return len(stripped) < 20


# Whether the task is done, why, the messages, how the agent ended, whether a judge said so, and the calls that a
# reviewer must see before the agent can go on.
Judged = tuple[bool, str, list[Any], str, str, list[dict[str, Any]]]


async def validate_and_retry(
    *,
    scoped_instruction: str,
    new_messages: list[Any],
    status: str,
    original_messages: list[Any],
    work: AgentWork,
    max_retries: int,
    state: Any,
    log_event: Any,
) -> Judged:
    """Run the task-validation judge and optionally re-execute the agent.

    Returns ``(task_satisfied, judge_reason, messages, status, judge_status, waiting)``
    where *judge_status* is ``"evaluated"``, ``"skipped"``, or ``"error"``. With
    ``waiting`` the retry stopped at calls that a reviewer must see first, and
    *messages* is the conversation to go on from.
    When a retry has failed, *messages* holds all attempts, as their tools have run. At the end is the best answer of them,
    see ``best_answer``: that the last attempt broke off does not take it away.
    """
    node_name = work.settings.node_name
    tools_available = sorted(work.tool_map)
    current_messages = all_messages = new_messages
    current_status = status
    attempts: list[AIMessage] = []  # the answer of each

    def with_the_best(messages: list[Any]) -> list[Any]:
        mark_parts(attempts)  # nobody is shown the others
        best = best_answer(attempts, in_json=work.settings.output_format == "json")
        return [*messages, best] if best else messages

    for attempt in range(max_retries + 1):
        agent_output = _last_text(current_messages)
        if is_refused(agent_output):
            return False, agent_output, with_the_best(all_messages), "failure:refused", "skipped", []
        _add_answer(attempts, current_messages)
        if accepted := await _needs_no_judge(agent_output, current_messages, tools_available, node_name, state, log_event):
            reason, judge_status = accepted
            return True, reason, current_messages, current_status, judge_status, []

        result = await _ask_the_judge(
            scoped_instruction, agent_output, current_messages, original_messages, tools_available, work, state,
        )
        judge_status = "evaluated" if result.checked else "error"

        if result.satisfied:
            await log_event(state, "task_validation_passed" if result.checked else "task_validation_not_checked")
            return True, result.reason, current_messages, current_status, judge_status, []

        # Before the last attempt counts as failed: the supervisor would start the agent again.
        done, unknown = writes_by_outcome(current_messages)
        if done or unknown:
            logger.info(
                "Agent '%s' task validation failed but write tools may have done their work (%s) — skipping retry to "
                "avoid duplicate side-effects",
                node_name, ", ".join(dict.fromkeys([*done, *unknown])),
            )
            await log_event(state, "task_validation_skipped_write_tools")
            reason = f"outcome_unknown:{','.join(unknown)}" if unknown else f"{WRITES_DONE}:{','.join(done)}: {result.reason}"
            # Satisfied is not true when a write is done. But the supervisor is a model, and could begin again.
            return not unknown, reason, current_messages, current_status, "skipped", []

        if attempt >= max_retries:
            await log_event(state, "task_validation_exhausted")
            logger.warning(
                "Agent '%s' task validation exhausted after %d retries",
                node_name, max_retries,
            )
            if _is_whole(current_messages):
                mark_parts(attempts[:-1])
            else:
                all_messages = with_the_best(all_messages)
            return False, result.reason, all_messages, "failure:task_unsatisfied", "evaluated", []

        await log_event(state, "task_validation_failed")
        logger.info(
            "Agent '%s' task validation failed (attempt %d/%d) — retrying",
            node_name, attempt + 1, max_retries,
        )
        retry = second_attempt("task", "[Supervisor Task — Retry] " + _what_to_do_better(
            result.retry_instruction or scoped_instruction, tools_available, node_name,
        ))
        if work.publish_status:
            await work.publish_status("thinking")

        try:
            current_messages, current_status, waiting = await run_mode(
                # In the agent's own mode, also when it has gone on as a solo agent after a pause. With the prompt of a
                # solo agent at the beginning, as in the first attempt: the other modes leave it out.
                work.settings.execution_mode, [*original_messages, retry], work, first=None,
            )

            # All of it, so that tool rounds, rejections and attempts are counted on after a pause.
            all_messages = [*all_messages, retry, *current_messages]
            if waiting:
                await log_event(state, "task_validation_waits")
                return False, "", all_messages, current_status, "skipped", waiting

            if current_status.startswith("failure"):
                await log_event(state, "task_validation_exhausted")
                _add_answer(attempts, current_messages)
                return False, f"retry failed: {current_status}", with_the_best(all_messages), current_status, "evaluated", []

        except Exception as exc:
            logger.error(
                "Agent '%s' retry execution failed: %s", node_name, type(exc).__name__,
            )
            reason = type(exc).__name__
            return False, f"retry error: {reason}", with_the_best(all_messages), f"failure:retry_error:{reason}", "error", []

    return True, "", current_messages, current_status, "evaluated", []


def _add_answer(attempts: list[AIMessage], messages: list[Any]) -> None:
    if answer := answer_in(messages).message:
        attempts.append(answer)


def _is_whole(messages: list[Any]) -> bool:
    text = plain(message.content) if (message := answer_in(messages).message) else ""
    return bool(text) and not is_failed_text(text) and not is_incomplete(text)


def _last_text(messages: list[Any]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and getattr(msg, "content", None):
            return extract_text_content(msg.content)
    return ""


async def _needs_no_judge(
    agent_output: str, messages: list[Any], tools_available: list[str], node_name: str, state: Any, log_event: Any,
) -> tuple[str, str] | None:
    """Why an answer is good without a judge, and the status of the judge. None when one must look at it."""
    if _is_image_generation_output(agent_output):
        logger.info(
            "Agent '%s' produced image-generation output; bypassing text-based task judge",
            node_name,
        )
        await log_event(state, "task_validation_skipped_image")
        return "image_generation_output", "skipped"

    from app.features.evaluation.eval_utils import detect_successful_task_completion
    tool_completion = detect_successful_task_completion(messages)
    if tool_completion:
        logger.info(
            "Agent '%s' write/communication tool confirmed success: %s; "
            "bypassing LLM task judge",
            node_name, tool_completion,
        )
        await log_event(state, "task_validation_skipped_tool_confirmed")
        return tool_completion, "evaluated"

    if not tools_available and len(agent_output) > 500:
        logger.info(
            "Agent '%s' has no tools and produced substantive output (%d chars); "
            "bypassing task judge to avoid tool-usage false negative",
            node_name, len(agent_output),
        )
        await log_event(state, "task_validation_skipped_no_tools")
        return "no_tools_substantive_output", "skipped"
    return None


async def _ask_the_judge(
    scoped_instruction: str,
    agent_output: str,
    messages: list[Any],
    original_messages: list[Any],
    tools_available: list[str],
    work: AgentWork,
    state: Any,
) -> TaskValidationResult:
    node_name = work.settings.node_name
    messages = [*steps_before(original_messages), *messages]  # what it has found before its limit supports it too
    tools_used = tools_called(messages)

    from app.features.evaluation.eval_utils import (
        build_plan_context,
        extract_original_query,
        extract_recent_tool_results,
    )

    tool_results = extract_recent_tool_results(messages)
    if tool_results:
        agent_output = (
            f"{agent_output}\n\n"
            f"[Tool execution results]\n{tool_results}"
        )

    plan = state.get("plan") or []
    step_index = steps_at_work(state).get(normalize_node_name(node_name), state.get("step_index", 0))
    context = activity_manager.build_state_context(state)
    tell("checking")
    result = await validate_agent_task(
        task_instruction=scoped_instruction,
        agent_output=agent_output,
        tools_available=tools_available,
        tools_used=tools_used,
        original_query=extract_original_query(original_messages),
        node_name=node_name,
        thread_id=context.get("thread_id", ""),
        workflow_id=context.get("workflow_id", ""),
        workflow_name=context.get("workflow_name", ""),
        plan_context=build_plan_context(plan, step_index) if plan else "",
        pii_guard_config=work.settings.pii_guard_config,
    )

    if not result.checked and not result.blocked and agent_output and tools_available and not tools_used:
        logger.warning(
            "Agent '%s' was not checked but tools were "
            "available and unused — treating as unsatisfied",
            node_name,
        )
        return _override_failopen_result(result, scoped_instruction, tools_available)
    return result


def _what_to_do_better(instruction: str, tools_available: list[str], node_name: str) -> str:
    if tools_available:
        instruction += (
            f"\n\nIMPORTANT: You may ONLY use these tools: "
            f"{', '.join(tools_available)}. "
            "Do NOT attempt to use any other tools or code execution."
        )
    else:
        instruction += (
            "\n\nIMPORTANT: You have NO tools available. "
            "Do NOT attempt code execution, tool calls, or reference any toolkit. "
            "Produce your answer directly from the provided data."
        )

    from app.utils.tool_usage_memory import format_few_shot_block
    few_shot = format_few_shot_block(node_name, tools_available)
    if few_shot:
        instruction = f"{instruction}\n\n{few_shot}"

    if "read_scratchpad" in tools_available and "write_scratchpad" in tools_available:
        instruction = (
            f"{instruction}\n\n"
            "IMPORTANT: Your previous attempt wrote findings to the scratchpad. "
            "Call read_scratchpad FIRST to review what you already found, then "
            "continue from where you left off instead of re-reading from the beginning."
        )
    return instruction
