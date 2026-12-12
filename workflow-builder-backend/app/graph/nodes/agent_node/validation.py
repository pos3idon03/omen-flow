"""Task validation and agent feedback construction."""

import functools
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.features.evaluation.task_judge import validate_agent_task
from app.features.observability import activity_manager
from app.features.workflow.agent_text import is_note, plain
from app.graph.nodes.code_exec_agent import run_code_exec
from app.graph.nodes.crew_agent import run_crew
from app.graph.nodes.debate_agent import run_debate
from app.graph.nodes.node_utils import normalize_node_name, steps_at_work
from app.graph.nodes.plan_execute_agent import run_plan_execute
from app.features.workflow.deep_agent_runner import run_deep_agent
from app.models.agent_feedback import AgentFeedback, _HANDOFF_MAX_LEN, _SUMMARY_MAX_LEN
from app.utils.agent_summary import sanitize_internal_urls, truncate_preserving_links
from app.utils.image_upload import MARKDOWN_IMAGE_RE
from app.utils.llm_compat.shared import has_tool_calls as _has_tool_calls
from app.utils.logger import get_logger
from app.utils.tool_classifier import is_write_tool

from .schema_utils import GuardApprovalRequired
from .solo_loop import run_solo

logger = get_logger(__name__)

from app.features.evaluation.task_judge import TaskValidationResult

_GROUNDING_METADATA_KEYS = ("grounding_metadata", "groundingMetadata")

_FAILOPEN_JUDGE_MARKERS = (
    "judge returned invalid json",
    "judge_error:",
)


def _is_failopen_with_unused_tools(
    reason: str,
    tools_available: list[str],
    tools_used: list[str],
) -> bool:
    """Detect a fail-open verdict where tools existed but none were called."""
    if not reason or not tools_available or tools_used:
        return False
    lower = reason.lower()
    return any(m in lower for m in _FAILOPEN_JUDGE_MARKERS)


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


def second_attempt(kind: str, text: str) -> HumanMessage:
    """What sends an agent back to its task. ``kind`` is which check did it, see ``retries_in``."""
    return HumanMessage(content=text, additional_kwargs={"retry": kind})


def retries_in(transcript: list[Any], kind: str) -> int:
    """How often this check has already sent the agent back, so that a pause gives no further attempts."""
    return sum(isinstance(m, HumanMessage) and m.additional_kwargs.get("retry") == kind for m in transcript)


def extract_native_tools_used(messages: list[Any]) -> list[str]:
    """Detect Gemini native tool usage from ``response_metadata`` grounding info.

    Gemini-native tools (e.g. Google Search) execute server-side and never
    produce ``tool_calls`` on the ``AIMessage``.  Instead, the Gemini API
    populates grounding metadata in ``response_metadata``.  This helper
    checks for that metadata so native tool invocations are not invisible
    to the evaluator / task judge.
    """
    native_tools: list[str] = []
    for msg in messages:
        if not isinstance(msg, AIMessage):
            continue
        meta = getattr(msg, "response_metadata", None) or {}
        for key in _GROUNDING_METADATA_KEYS:
            if meta.get(key) and "google_search" not in native_tools:
                native_tools.append("google_search")
                break
    return native_tools


_GENERATED_IMAGE_URL_LINE_RE = re.compile(
    r"Generated Image URL:\s*https?://[^\s]+",
)

_GEMINI_ARTIFACT_RE = re.compile(
    r"\{['\"]type['\"]:\s*['\"](?:thinking|reasoning)['\"],\s*['\"](?:thinking|reasoning)['\"]:\s*\w+\}",
)


def _has_successful_write_tool_calls(messages: list[Any]) -> list[str]:
    """Return names of write tools that were called and got non-error results.

    Used to prevent task-validation retries from re-executing idempotent
    write actions (e.g. publishing a LinkedIn post twice).
    """
    tool_call_ids_to_name: dict[str, str] = {}
    for msg in messages:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            for tc in msg.tool_calls:
                name = tc.get("name", "")
                call_id = tc.get("id", "")
                if name and call_id and is_write_tool(name):
                    tool_call_ids_to_name[call_id] = name

    succeeded: list[str] = []
    for msg in messages:
        if not isinstance(msg, ToolMessage):
            continue
        call_id = getattr(msg, "tool_call_id", "")
        if call_id not in tool_call_ids_to_name:
            continue
        raw_content = getattr(msg, "content", "") or ""
        if isinstance(raw_content, list):
            raw_content = " ".join(
                block.get("text", "") if isinstance(block, dict) else str(block)
                for block in raw_content
            )
        content: str = raw_content
        extra = getattr(msg, "additional_kwargs", {}) or {}
        if extra.get("is_permanent") or content.lower().startswith("error"):
            continue
        name = tool_call_ids_to_name[call_id]
        if name not in succeeded:
            succeeded.append(name)
    return succeeded


def _is_image_generation_output(text: str) -> bool:
    """Return True when the output is primarily uploaded image markdown links.

    The text-based task judge cannot evaluate visual content, so image-
    generation outputs (produced by ``extract_and_upload_images``) should
    bypass validation to avoid spurious retries.

    Also strips Gemini thinking/reasoning block artifacts that may leak
    into the content string via normalisation.

    Requires at least one real ``![…](url)`` markdown image link to be
    present — short text without any image links (e.g. a placeholder like
    ``[Image URL]``) is NOT treated as successful image output.
    """
    if not text:
        return False
    if not MARKDOWN_IMAGE_RE.search(text):
        return False
    stripped = MARKDOWN_IMAGE_RE.sub("", text)
    stripped = _GENERATED_IMAGE_URL_LINE_RE.sub("", stripped)
    stripped = _GEMINI_ARTIFACT_RE.sub("", stripped).strip()
    return len(stripped) < 20


async def build_agent_feedback(
    new_messages: list[Any],
    status: str,
    *,
    summary_max_len: int = _SUMMARY_MAX_LEN,
    task_satisfied: bool = True,
    task_judge_reason: str = "",
    tools_available: list[str] | None = None,
    judge_status: str = "evaluated",
) -> AgentFeedback:
    """Derive a structured AgentFeedback from execution artefacts."""
    tools_used: list[str] = []
    for msg in new_messages:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            for tc in msg.tool_calls:
                name = tc.get("name", "")
                if name and name not in tools_used:
                    tools_used.append(name)
    for nt in extract_native_tools_used(new_messages):
        if nt not in tools_used:
            tools_used.append(nt)

    final_content = ""
    for msg in reversed(new_messages):
        if isinstance(msg, AIMessage) and getattr(msg, "content", None) and not is_note(msg):
            raw = msg.content
            text = raw if isinstance(raw, str) else str(raw)
            text = text.strip().strip("\u200b").strip()
            if text:
                final_content = text
                break

    summary = truncate_preserving_links(sanitize_internal_urls(final_content), limit=summary_max_len) if final_content else ""

    if status.startswith("failure"):
        fb_status = "failure"
    elif status == "success:partial":
        fb_status = "partial"
    elif status.startswith("success"):
        fb_status = "success"
    else:
        fb_status = "failure"

    error_detail = ""
    if fb_status == "failure":
        parts = status.split(":", 1)
        error_detail = parts[1] if len(parts) == 2 else status

    continuation_needed = fb_status == "partial"
    next_step_hint = ""
    if continuation_needed:
        notes = [plain(m.content) for m in new_messages if isinstance(m, AIMessage) and is_note(m)]
        hints = [n[len("[NEXT:"):-1].strip() for n in notes if n.startswith("[NEXT:") and n.endswith("]")]
        if hints:
            next_step_hint = hints[-1][:200]
        elif summary:
            next_step_hint = summary[-100:]

    handoff_output = ""
    if final_content:
        handoff_output = truncate_preserving_links(
            final_content, limit=_HANDOFF_MAX_LEN,
        )

    return AgentFeedback(
        status=fb_status,
        result_summary=summary,
        data_collected=[],
        clarification_needed="",
        error_detail=error_detail,
        tools_available=tools_available or [],
        tools_used=tools_used,
        continuation_needed=continuation_needed,
        next_step_hint=next_step_hint,
        task_satisfied=task_satisfied,
        task_judge_reason=task_judge_reason,
        handoff_output=handoff_output,
        judge_status=judge_status,
    )


async def validate_and_retry(
    *,
    scoped_instruction: str,
    new_messages: list[Any],
    status: str,
    original_messages: list[Any],
    effective_prompt: str,
    execution_mode: str,
    node_name: str,
    tool_map: dict[str, Any],
    llm: Any,
    llm_with_tools: Any,
    llm_followup: Any,
    guard_configs: dict[str, dict[str, Any]],
    max_retries: int,
    max_tool_rounds: int,
    max_llm_retries: int,
    publish_status: Any,
    execute_tool_calls_fn: Any,
    invoker: Any,
    normalizer: Any,
    state: Any,
    log_event: Any,
    fallback_llm_factories: list[Any] | None = None,
    plan_config: dict[str, Any],
    library_tool_names: list[str] | None = None,
) -> tuple[bool, str, list[Any], str, str, list[dict[str, Any]]]:
    """Run the task-validation judge and optionally re-execute the agent.

    Returns ``(task_satisfied, judge_reason, messages, status, judge_status, waiting)``
    where *judge_status* is ``"evaluated"``, ``"skipped"``, or ``"error"``. With
    ``waiting`` the retry stopped at calls that a reviewer must see first, and
    *messages* is the conversation to go on from.
    """
    ctx = activity_manager.build_state_context(state)
    thread_id = ctx.get("thread_id", "")
    workflow_id = ctx.get("workflow_id", "")
    workflow_name = ctx.get("workflow_name", "")

    tools_available = sorted(
        set(tool_map.keys()) | set(library_tool_names or [])
    )

    first_human_text = ""
    for msg in original_messages:
        if isinstance(msg, HumanMessage):
            raw = msg.content
            first_human_text = raw if isinstance(raw, str) else str(raw)
            break

    current_messages = all_messages = new_messages
    current_status = status

    for attempt in range(max_retries + 1):
        agent_output = ""
        for msg in reversed(current_messages):
            if isinstance(msg, AIMessage) and getattr(msg, "content", None):
                raw = msg.content
                agent_output = raw if isinstance(raw, str) else str(raw)
                break

        if _is_image_generation_output(agent_output):
            logger.info(
                "Agent '%s' produced image-generation output; bypassing text-based task judge",
                node_name,
            )
            await log_event(state, "task_validation_skipped_image")
            return True, "image_generation_output", current_messages, current_status, "skipped", []

        from app.features.evaluation.eval_utils import detect_successful_task_completion
        tool_completion = detect_successful_task_completion(current_messages)
        if tool_completion:
            logger.info(
                "Agent '%s' write/communication tool confirmed success: %s; "
                "bypassing LLM task judge",
                node_name, tool_completion,
            )
            await log_event(state, "task_validation_skipped_tool_confirmed")
            return True, tool_completion, current_messages, current_status, "evaluated", []

        if not tools_available and len(agent_output) > 500:
            logger.info(
                "Agent '%s' has no tools and produced substantive output (%d chars); "
                "bypassing task judge to avoid tool-usage false negative",
                node_name, len(agent_output),
            )
            await log_event(state, "task_validation_skipped_no_tools")
            return True, "no_tools_substantive_output", current_messages, current_status, "skipped", []

        tools_used: list[str] = []
        for msg in current_messages:
            if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
                for tc in msg.tool_calls:
                    name = tc.get("name", "")
                    if name and name not in tools_used:
                        tools_used.append(name)
        for nt in extract_native_tools_used(current_messages):
            if nt not in tools_used:
                tools_used.append(nt)

        from app.features.evaluation.eval_utils import (
            build_plan_context,
            extract_recent_tool_results,
        )

        tool_results = extract_recent_tool_results(current_messages)
        if tool_results:
            agent_output = (
                f"{agent_output}\n\n"
                f"[Tool execution results]\n{tool_results}"
            )

        plan = state.get("plan") or []
        step_index = steps_at_work(state).get(normalize_node_name(node_name), state.get("step_index", 0))
        plan_ctx = build_plan_context(plan, step_index) if plan else ""

        result = await validate_agent_task(
            task_instruction=scoped_instruction,
            agent_output=agent_output,
            tools_available=tools_available,
            tools_used=tools_used,
            original_query=first_human_text,
            node_name=node_name,
            thread_id=thread_id,
            workflow_id=workflow_id,
            workflow_name=workflow_name,
            plan_context=plan_ctx,
        )

        if result.satisfied and _is_failopen_with_unused_tools(
            result.reason, tools_available, tools_used,
        ):
            logger.warning(
                "Agent '%s' task judge fail-opened (%s) but tools were "
                "available and unused — treating as unsatisfied",
                node_name, result.reason[:120],
            )
            result = _override_failopen_result(
                result, scoped_instruction, tools_available,
            )

        _judge_status = "error" if result.confidence == 0.0 else "evaluated"

        if result.satisfied:
            await log_event(state, "task_validation_passed")
            return True, result.reason, current_messages, current_status, _judge_status, []

        if attempt >= max_retries:
            await log_event(state, "task_validation_exhausted")
            logger.warning(
                "Agent '%s' task validation exhausted after %d retries: %s",
                node_name, max_retries, result.reason[:200],
            )
            return False, result.reason, current_messages, "failure:task_unsatisfied", "evaluated", []

        succeeded_writes = _has_successful_write_tool_calls(current_messages)
        if succeeded_writes:
            logger.info(
                "Agent '%s' task validation failed but write tools already "
                "executed successfully (%s) — skipping retry to avoid "
                "duplicate side-effects",
                node_name, ", ".join(succeeded_writes),
            )
            await log_event(state, "task_validation_skipped_write_tools")
            return True, (
                f"write_tools_already_executed:{','.join(succeeded_writes)}"
            ), current_messages, current_status, "skipped", []

        await log_event(state, "task_validation_failed")
        logger.info(
            "Agent '%s' task validation failed (attempt %d/%d): %s — retrying",
            node_name, attempt + 1, max_retries, result.reason[:200],
        )

        retry_instruction = result.retry_instruction or scoped_instruction

        if tools_available:
            retry_instruction += (
                f"\n\nIMPORTANT: You may ONLY use these tools: "
                f"{', '.join(tools_available)}. "
                "Do NOT attempt to use any other tools or code execution."
            )
        else:
            retry_instruction += (
                "\n\nIMPORTANT: You have NO tools available. "
                "Do NOT attempt code execution, tool calls, or reference any toolkit. "
                "Produce your answer directly from the provided data."
            )

        from app.utils.tool_usage_memory import format_few_shot_block
        few_shot = format_few_shot_block(node_name, tools_available)
        if few_shot:
            retry_instruction = f"{retry_instruction}\n\n{few_shot}"

        has_scratchpad = "read_scratchpad" in tool_map and "write_scratchpad" in tool_map
        if has_scratchpad:
            retry_instruction = (
                f"{retry_instruction}\n\n"
                "IMPORTANT: Your previous attempt wrote findings to the scratchpad. "
                "Call read_scratchpad FIRST to review what you already found, then "
                "continue from where you left off instead of re-reading from the beginning."
            )

        retry_messages = list(original_messages) + [
            second_attempt("task", f"[Supervisor Task — Retry] {retry_instruction}"),
        ]

        if publish_status:
            await publish_status("thinking")

        invoke_fn_with_fb = functools.partial(
            invoker.invoke_with_retry,
            fallback_llm_factories=fallback_llm_factories,
        ) if fallback_llm_factories else invoker.invoke_with_retry

        try:
            if execution_mode == "plan_execute":
                current_messages, current_status, waiting = await run_plan_execute(
                    messages=retry_messages,
                    system_prompt=effective_prompt,
                    llm=llm,
                    llm_with_tools=llm_with_tools,
                    llm_followup=llm_followup,
                    tool_map=tool_map,
                    node_name=node_name,
                    max_plan_steps=plan_config.get("max_plan_steps", 10),
                    guard_configs=guard_configs,
                    execute_tool_calls_fn=execute_tool_calls_fn,
                    normalize_content_fn=normalizer.normalize_ai_message,
                    has_tool_calls_fn=_has_tool_calls,
                    invoke_fn=invoke_fn_with_fb,
                    GuardApprovalRequired=GuardApprovalRequired,
                    tool_name_to_skill_id=plan_config.get("tool_name_to_skill_id"),
                )
            elif execution_mode == "crew":
                current_messages, current_status, waiting = await run_crew(
                    messages=retry_messages,
                    system_prompt=effective_prompt,
                    llm=llm,
                    llm_with_tools=llm_with_tools,
                    llm_followup=llm_followup,
                    tool_map=tool_map,
                    tool_name_to_skill_id=plan_config.get("tool_name_to_skill_id", {}),
                    node_name=node_name,
                    crew_config=plan_config.get("crew_config", {}),
                    guard_configs=guard_configs,
                    execute_tool_calls_fn=execute_tool_calls_fn,
                    normalize_content_fn=normalizer.normalize_ai_message,
                    has_tool_calls_fn=_has_tool_calls,
                    invoke_fn=invoke_fn_with_fb,
                    GuardApprovalRequired=GuardApprovalRequired,
                )
            elif execution_mode == "debate":
                current_messages, current_status, waiting = await run_debate(
                    messages=retry_messages,
                    system_prompt=effective_prompt,
                    llm=llm,
                    node_name=node_name,
                    debate_config=plan_config.get("debate_config", {}),
                )
            elif execution_mode == "code_exec":
                current_messages, current_status, waiting = await run_code_exec(
                    messages=retry_messages,
                    system_prompt=effective_prompt,
                    llm=llm,
                    node_name=node_name,
                    code_exec_config=plan_config.get("code_exec_config", {}),
                )
            elif execution_mode == "deep_agent":
                current_messages, current_status, waiting = await run_deep_agent(
                    messages=retry_messages,
                    system_prompt=effective_prompt,
                    llm=llm,
                    tool_map=tool_map,
                    node_name=node_name,
                    deep_config=plan_config.get("deep_agent_config", {}),
                    llm_config=plan_config.get("llm_config", {}),
                    # No pause after the judge: it is asked again when the node continues, and may decide otherwise.
                    review_tool=plan_config["review_tool"],
                )
            else:
                solo_msgs = [SystemMessage(content=effective_prompt)] + retry_messages if effective_prompt else retry_messages
                current_messages, current_status, waiting = await run_solo(
                    messages=solo_msgs,
                    llm_with_tools=llm_with_tools,
                    llm_followup=llm_followup,
                    tool_map=tool_map,
                    node_name=node_name,
                    guard_configs=guard_configs,
                    publish_status=publish_status,
                    execute_tool_calls_fn=execute_tool_calls_fn,
                    invoker=invoker,
                    normalizer=normalizer,
                    max_tool_rounds=max_tool_rounds,
                    max_llm_retries=max_llm_retries,
                    fallback_llm_factories=fallback_llm_factories,
                )

            # All of it, so that tool rounds, rejections and attempts are counted on after a pause.
            all_messages = [*all_messages, retry_messages[-1], *current_messages]
            if waiting:
                await log_event(state, "task_validation_waits")
                return False, "", all_messages, current_status, "skipped", waiting

            if current_status.startswith("failure"):
                await log_event(state, "task_validation_exhausted")
                return False, f"retry failed: {current_status}", current_messages, current_status, "evaluated", []

        except Exception as exc:
            logger.error(
                "Agent '%s' retry execution failed: %s", node_name, type(exc).__name__,
            )
            reason = type(exc).__name__
            return False, f"retry error: {reason}", current_messages, f"failure:retry_error:{reason}", "error", []

    return True, "", current_messages, current_status, "evaluated", []
