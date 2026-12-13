"""Deep-agent orchestrator: plan and execute ad-hoc requests across standalone agents.

The orchestrator works in three phases:
1. **Planning** -- an LLM reviews the user intent against all available agents
   and produces a structured execution plan, or asks clarifying questions first.
2. **Execution** -- each plan step is delegated to the matching standalone agent
   via ``run_standalone_agent_stream``.  Step outputs include both a concise
   summary and the full detailed output.  If an agent asks for clarification
   mid-execution, the plan pauses and a ``step_clarification`` event is emitted.
   If it needs a reviewer, the plan waits for the answer (see ``waiting_steps``).
3. **Resumption** -- after the user answers, ``stream_resume_execute`` picks up
   from the paused step and continues the remaining plan.

Both phases stream SSE events so the chat frontend can render progress in real time.
All traces are grouped under a single parent span in Phoenix for end-to-end visibility.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, AsyncIterator

from langchain_core.messages import HumanMessage, SystemMessage

from app.utils.config import get_env_int

from app.dal import agent_dal, deep_agent_conversation_dal
from app.features.agents.agent_access_manager import list_user_accessible_agent_ids
from app.utils.llm_compat import detect_vendor
from app.features.tracing.tracing_projects import (
    get_main_agentic_input_project_name,
    project_scope,
)
from app.features.settings.settings_manager import get_system_llm_config
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.features.workflow.prompt_builder import build_date_context
from app.features.observability import activity_manager
from app.utils.errors import ConversationRefusedError, QuestionNotReadError, RunStoppedError, code_of, text_for_people
from app.utils.logger import get_logger

logger = get_logger(__name__)

# What the direct stream says about an error. The log has its own text, which can hold anything.
STEP_FAILED_MESSAGE = "This step failed. Please try again."
PLAN_FAILED_MESSAGE = "The plan could not be finished. Please try again."

# Internal orchestration only: do not apply global PII guardrails.
# Each downstream standalone agent applies its own per-agent pii_guard_config.
_ORCHESTRATOR_PII_GUARD: dict[str, Any] = {"enabled": False}

_ORIGIN_WORKFLOW_NAMES: dict[str, str] = {
    "free_planning": "Free Planning",
    "deep_agent": "Deep Agent",
}


def _resolve_workflow_name(origin: str | None) -> str:
    """Map an origin value to the workflow_name used in observability."""
    return _ORIGIN_WORKFLOW_NAMES.get(origin or "", "Deep Agent")

_PLAN_SYSTEM_PROMPT = """\
You are the Deep Agent Orchestrator. You receive a user's ad-hoc request and a
catalogue of available agents, and you must produce EITHER a structured execution
plan OR a set of clarifying questions when the request is ambiguous.

Available agents (JSON array):
{agents_json}

Rules:
- If the user's request is unclear, missing key details, or could be interpreted
  in multiple ways, respond with type "clarification" and ask targeted questions.
- If you have enough information, respond with type "plan".
- Choose ONLY agents from the catalogue above. Reference them by exact id and name.
- Order steps logically: later steps may depend on earlier results.
- Each step must specify which agent to invoke and what input to give it.
- If no agent fits a step, explain in the reasoning that the step cannot be fulfilled.
- Keep the plan concise — prefer fewer steps when possible.
- NEVER redact, mask, or replace email addresses. Email addresses are operational
  data required by agents to complete tasks. Preserve them exactly as provided.
- You may redact other sensitive personal information (passwords, API keys, etc.).

Respond ONLY with a JSON object (no markdown fences, no commentary) in one of these schemas:

Plan response:
{{
  "type": "plan",
  "reasoning": "<brief explanation of the plan>",
  "steps": [
    {{
      "step_number": 1,
      "agent_id": "<uuid>",
      "agent_name": "<name>",
      "description": "<what this step does>",
      "expected_input": "<what the agent receives>"
    }}
  ]
}}

Clarification response:
{{
  "type": "clarification",
  "message": "<brief context for why you need more information>",
  "questions": ["<question 1>", "<question 2>"]
}}
"""

_CLARIFICATION_CHECK_PROMPT = """\
Analyze the following agent output and determine whether the agent is requesting
additional information from the user before it can complete its task.

Agent output:
{output}

Respond ONLY with a JSON object (no markdown fences):
{{
  "needs_clarification": true/false,
  "message": "<brief context if needs_clarification is true, else empty string>",
  "questions": ["<question 1>", ...] // empty array if needs_clarification is false
}}
"""


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _get_llm_with_fallback():
    """Resolve the system LLM walking the priority chain on failure."""
    priorities = ["primary", "secondary", "tertiary"]
    last_exc: Exception | None = None
    for priority in priorities:
        try:
            cfg = await get_system_llm_config(priority)
            llm = init_chat_llm_from_db(cfg, pii_guard_config=_ORCHESTRATOR_PII_GUARD)
            return llm, cfg
        except Exception as exc:
            logger.warning("LLM init failed at %s priority: %s", priority, type(exc).__name__)
            last_exc = exc
    raise last_exc or RuntimeError("No LLM configured")


async def _build_agents_catalogue(
    user_id: str | None = None,
    has_full_access: bool = True,
    agent_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch standalone agents the user may invoke and return a simplified catalogue.

    When *agent_ids* is provided the catalogue is restricted to only those
    agents (e.g. when scoped to a job position).
    """
    rows = await agent_dal.list_agents()

    if not has_full_access:
        allowed_ids = await list_user_accessible_agent_ids(user_id)
        rows = [r for r in rows if str(r["id"]) in allowed_ids]

    if agent_ids is not None:
        scope = {str(aid) for aid in agent_ids}
        rows = [r for r in rows if str(r["id"]) in scope]

    catalogue: list[dict[str, Any]] = []
    for row in rows:
        config = row.get("config", {}) or {}
        catalogue.append({
            "id": row["id"],
            "name": row.get("name", ""),
            "description": row.get("description", ""),
            "skills": [
                s.get("name", s) if isinstance(s, dict) else str(s)
                for s in config.get("skills", [])
            ],
            "execution_mode": config.get("execution_mode", "solo"),
        })
    return catalogue


async def _invoke_planner(
    llm: Any,
    intent: str,
    agents_catalogue: list[dict[str, Any]],
    conversation_history: list[dict[str, str]],
) -> tuple[dict[str, Any], Any]:
    """Ask the LLM to produce an execution plan or clarifying questions.

    Returns ``(parsed_plan, llm_response)`` so the caller can extract
    token-usage metadata from the raw LLM response object.
    """
    agents_json = json.dumps(agents_catalogue, indent=2, ensure_ascii=False)
    system_prompt = _PLAN_SYSTEM_PROMPT.format(agents_json=agents_json)

    date_ctx = build_date_context()
    system_prompt = f"{system_prompt}\n\n{date_ctx}"

    history_text = "\n".join(
        f"{m.get('role', 'user')}: {m.get('content', '')}"
        for m in conversation_history
    ).strip()

    user_prompt = f"User request:\n{intent}"
    if history_text:
        user_prompt += f"\n\nConversation so far:\n{history_text}"

    response = await llm.ainvoke([
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ])

    content = (
        response.content
        if isinstance(response.content, str)
        else str(response.content)
    ).strip()

    content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        logger.error("LLM returned non-JSON plan: %.500s", content)
        return {
            "type": "plan",
            "reasoning": "Failed to parse plan from LLM response.",
            "steps": [],
            "raw_response": content,
        }, response

    if "type" not in parsed:
        parsed["type"] = "plan"

    return parsed, response


_CLARIFICATION_PATTERNS = [
    re.compile(r"(?:I|we)\s+(?:need|require)\s+(?:more|additional|further|a few)\s+(?:information|details|clarification|input)", re.I),
    re.compile(r"(?:could|can|would)\s+you\s+(?:please\s+)?(?:provide|specify|share|clarify|confirm)", re.I),
    re.compile(r"(?:before\s+(?:I|we)\s+can\s+(?:proceed|continue|complete|build))", re.I),
    re.compile(r"(?:please\s+(?:provide|specify|answer|respond|let me know))", re.I),
    re.compile(r"(?:what\s+(?:is|are)\s+(?:the|your)\s+(?:desired|preferred|expected|target))", re.I),
    re.compile(r"(?:is\s+there\s+any(?:thing)?\s+(?:specific|else|additional|other))", re.I),
]


def _looks_like_clarification(text: str) -> bool:
    """Fast heuristic check before falling back to LLM classification."""
    question_marks = text.count("?")
    if question_marks < 1:
        return False
    return any(pat.search(text) for pat in _CLARIFICATION_PATTERNS)


_INTENT_WITHOUT_ACTION_PATTERNS = [
    re.compile(r"I (?:will|'ll) (?:now |begin |start |proceed )", re.I),
    re.compile(r"(?:Let me|I'm going to) (?:create|set up|build|generate|prepare)", re.I),
    re.compile(r"I'll begin by (?:setting up|creating|building)", re.I),
]


def _detect_incomplete_step(raw_result: str, tools_were_called: bool) -> bool:
    """Return True when the agent stated intent to act but used no tools."""
    if tools_were_called:
        return False
    return any(pat.search(raw_result) for pat in _INTENT_WITHOUT_ACTION_PATTERNS)


async def _detect_step_clarification(
    llm: Any,
    raw_output: str,
) -> dict[str, Any] | None:
    """Detect if an agent's output is a clarification request.

    Returns a dict with ``message`` and ``questions`` if the agent is
    asking for more info, otherwise ``None``.
    """
    if not _looks_like_clarification(raw_output):
        return None

    if not llm:
        questions = [
            line.strip().lstrip("0123456789.*-) ")
            for line in raw_output.split("\n")
            if "?" in line and len(line.strip()) > 10
        ]
        if questions:
            return {
                "message": raw_output.split("?")[0].split("\n")[0].strip(),
                "questions": questions[:10],
            }
        return None

    prompt = _CLARIFICATION_CHECK_PROMPT.format(output=raw_output[:4000])
    try:
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        content = (
            response.content
            if isinstance(response.content, str)
            else str(response.content)
        ).strip()
        content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(content)
        if parsed.get("needs_clarification"):
            return {
                "message": parsed.get("message", ""),
                "questions": parsed.get("questions", []),
            }
    except (json.JSONDecodeError, Exception) as exc:
        logger.warning("Clarification detection LLM failed: %s", type(exc).__name__)
        questions = [
            line.strip().lstrip("0123456789.*-) ")
            for line in raw_output.split("\n")
            if "?" in line and len(line.strip()) > 10
        ]
        if questions:
            return {
                "message": "The agent needs additional information to proceed.",
                "questions": questions[:10],
            }

    return None


# ---------------------------------------------------------------------------
# Tracing helpers
# ---------------------------------------------------------------------------

_SPAN_KIND_ATTR = "openinference.span.kind"


def _get_tracer():
    """Return an OTel tracer for the deep-agent orchestrator."""
    try:
        from opentelemetry import trace as otel_trace
        return otel_trace.get_tracer("deep_agent_orchestrator")
    except ImportError:
        return None


@contextmanager
def _noop_span():
    """Fallback context manager when OTel is unavailable."""
    yield None


# ---------------------------------------------------------------------------
# Conversation persistence helpers
# ---------------------------------------------------------------------------

_RAW_OUTPUT_MAX_CHARS = 100_000
_PARTIAL_OUTPUT_THRESHOLD = 200


async def _persist_message(
    conversation_id: str,
    role: str,
    content: str,
    message_type: str = "message",
    metadata: dict[str, Any] | None = None,
) -> None:
    """Best-effort save of a message to the deep_agent_messages table."""
    try:
        await deep_agent_conversation_dal.save_message({
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "message_type": message_type,
            **({"metadata": metadata} if metadata else {}),
        })
    except Exception as exc:
        # The text of a database error can repeat the message.
        logger.warning("Deep-agent message not saved: type=%s error=%s", message_type, type(exc).__name__)


async def _update_conversation_status(
    conversation_id: str,
    user_id: str,
    status: str,
) -> None:
    """Best-effort update of the conversation status field."""
    try:
        await deep_agent_conversation_dal.update_conversation(
            conversation_id, user_id=user_id, data={"status": status},
        )
    except Exception as exc:
        logger.warning(
            "Failed to update deep-agent conversation status to %s: %s",
            status, type(exc).__name__,
        )


async def _persist_step_result(
    conversation_id: str,
    step_num: int,
    agent_name: str,
    meta: dict[str, Any],
) -> None:
    """Persist the result of a completed execution step."""
    clarification = meta.get("clarification")
    if clarification:
        await _persist_message(
            conversation_id,
            role="assistant",
            content=json.dumps({
                "message": clarification.get("message", ""),
                "questions": clarification.get("questions", []),
                "step": step_num,
            }),
            message_type="message",
            metadata={"step": step_num, "agent_name": agent_name},
        )
        return

    raw_result = meta.get("raw_result", "(no output)")
    summary = meta.get("summary", "")
    is_error = not summary and raw_result.startswith("Step timed out")

    if is_error:
        await _persist_message(
            conversation_id,
            role="system",
            content=f"Step {step_num} error: {raw_result}",
            message_type="step_result",
            metadata={"step": step_num, "error": True},
        )
    else:
        truncated_raw = raw_result[:_RAW_OUTPUT_MAX_CHARS]
        await _persist_message(
            conversation_id,
            role="assistant",
            content=summary or raw_result,
            message_type="step_result",
            metadata={
                "step": step_num,
                "agent_name": agent_name,
                "raw_output": truncated_raw,
            },
        )


# ---------------------------------------------------------------------------
# Public streaming entry points
# ---------------------------------------------------------------------------


async def stream_plan(
    intent: str,
    conversation_history: list[dict[str, str]],
    user_id: str,
    has_full_agent_access: bool = True,
    conversation_id: str | None = None,
    agent_ids: list[str] | None = None,
    origin: str | None = None,
) -> AsyncIterator[str]:
    """Generate an execution plan (or ask clarifying questions) and stream SSE events.

    When *agent_ids* is provided the catalogue is restricted to those agents
    (used for job-position-scoped free planning).

    All tracing is scoped to the ``main-agentic-input`` Phoenix project.
    """
    started_at = datetime.now(UTC)
    tracer = _get_tracer()
    workflow_name = _resolve_workflow_name(origin)
    thread_id = f"deep-agent-plan-{user_id}"

    await activity_manager.log_event(
        thread_id=thread_id,
        workflow_name=workflow_name,
        source="deep_agent_orchestrator",
        event_type="workflow_started",
        actor_name="deep_agent_planner",
        started_at=started_at,
    )

    try:
        yield _sse_event({"type": "planning"})

        llm, llm_cfg = await _get_llm_with_fallback()
        agents_catalogue = await _build_agents_catalogue(
            user_id=user_id,
            has_full_access=has_full_agent_access,
            agent_ids=agent_ids,
        )

        if not agents_catalogue:
            yield _sse_event({
                "type": "error",
                "content": "No agents are available. Create agents in the workflow builder first.",
            })
            yield _sse_event({"type": "done"})
            await activity_manager.log_event(
                thread_id=thread_id,
                workflow_name=workflow_name,
                source="deep_agent_orchestrator",
                event_type="workflow_completed",
                finished_at=datetime.now(UTC),
            )
            return

        llm_response = None
        with project_scope(get_main_agentic_input_project_name()):
            span_ctx = (
                tracer.start_as_current_span(
                    "deep-agent-plan",
                    attributes={
                        _SPAN_KIND_ATTR: "CHAIN",
                        "deep_agent.conversation_id": conversation_id or "",
                        "deep_agent.user_id": user_id,
                        "deep_agent.phase": "planning",
                    },
                )
                if tracer
                else _noop_span()
            )
            with span_ctx:
                plan_data, llm_response = await _invoke_planner(
                    llm, intent, agents_catalogue, conversation_history,
                )

        response_type = plan_data.get("type", "plan")

        if response_type == "clarification":
            yield _sse_event({
                "type": "clarification",
                "message": plan_data.get("message", ""),
                "questions": plan_data.get("questions", []),
            })
        else:
            yield _sse_event({"type": "plan", "plan": plan_data})

        try:
            vendor_name = str(llm_cfg.get("vendor_name", ""))
            configured_model = str(
                llm_cfg.get("name") or llm_cfg.get("model_name") or ""
            )
            usage = await activity_manager.extract_usage_details(
                llm_response,
                configured_vendor_name=vendor_name,
                configured_model_name=configured_model,
                fallback_vendor_name=detect_vendor(llm_cfg),
            )
            await activity_manager.log_event(
                thread_id=thread_id,
                workflow_name=workflow_name,
                source="deep_agent_orchestrator",
                event_type="llm_response",
                actor_name="deep_agent_planner",
                node_name="deep_agent_planner",
                node_type="orchestrator",
                model_name=usage.get("model_name", configured_model),
                prompt_tokens=usage.get("prompt_tokens", 0),
                completion_tokens=usage.get("completion_tokens", 0),
                total_tokens=usage.get("total_tokens", 0),
                prompt_tokens_cost=usage.get("prompt_tokens_cost", 0.0),
                completion_tokens_cost=usage.get("completion_tokens_cost", 0.0),
                total_cost=usage.get("total_cost", 0.0),
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
        except Exception as exc:
            logger.warning("Failed to log deep-agent plan activity: %s", type(exc).__name__)

        await activity_manager.log_event(
            thread_id=thread_id,
            workflow_name=workflow_name,
            source="deep_agent_orchestrator",
            event_type="workflow_completed",
            finished_at=datetime.now(UTC),
        )

    except Exception as exc:
        logger.error("Deep agent plan generation failed: %s", type(exc).__name__)
        yield _sse_event({"type": "error", "content": text_for_people(exc), **code_of(exc)})
        await activity_manager.log_event(
            thread_id=thread_id,
            workflow_name=workflow_name,
            source="deep_agent_orchestrator",
            event_type="workflow_error",
            finished_at=datetime.now(UTC),
        )

    yield _sse_event({"type": "done"})


def _get_step_timeout() -> int:
    """Per-step execution timeout in seconds. Default 300 (5 min)."""
    return max(60, get_env_int("DEEP_AGENT_STEP_TIMEOUT", 300))


async def _run_step(
    step: dict[str, Any],
    *,
    accumulated_context: str,
    user_id: str,
    project_name: str,
    tracer: Any,
    llm: Any | None,
    workflow_name: str = "Deep Agent",
) -> AsyncIterator[str]:
    """Execute a single plan step and yield SSE events.

    Yields ``step_start``, tool/chunk events, and finally either
    ``step_done`` (with ``result`` + ``raw_output``) or
    ``step_clarification`` if the agent asks for more info.

    Each step is subject to a configurable timeout (``DEEP_AGENT_STEP_TIMEOUT``
    env var, default 300s).  If the timeout fires the step is aborted and a
    ``step_error`` is emitted with whatever partial output was collected.

    The last yielded event is a JSON-encoded metadata dict (prefixed
    ``__meta__:``) carrying ``raw_result``, ``summary``, and optionally
    ``clarification`` so the caller can update its accumulated context.
    """
    from app.features.workflow.agent_tester import run_standalone_agent_stream

    step_num = step.get("step_number", 0)
    agent_id = step.get("agent_id", "")
    agent_name = step.get("agent_name", "Unknown")
    description = step.get("description", "")
    expected_input = step.get("expected_input", "")

    yield _sse_event({
        "type": "step_start",
        "step": step_num,
        "agent_name": agent_name,
        "description": description,
    })

    message = expected_input or description
    if accumulated_context:
        message = f"{accumulated_context}\nCurrent task: {message}"

    step_text_parts: list[str] = []
    thinking_parts: list[str] = []
    done_response: str = ""
    tools_were_called: bool = False

    step_span_ctx = (
        tracer.start_as_current_span(
            f"step-{step_num}-{agent_name}",
            attributes={
                _SPAN_KIND_ATTR: "AGENT",
                "deep_agent.step": step_num,
                "deep_agent.agent_id": agent_id,
                "deep_agent.agent_name": agent_name,
            },
        )
        if tracer
        else _noop_span()
    )
    timed_out = False
    step_timeout = _get_step_timeout()

    with step_span_ctx:
        try:
            async for chunk in run_standalone_agent_stream(
                agent_id=agent_id,
                message=message,
                requester_user_id=user_id,
                project_name_override=project_name,
                timeout_seconds=step_timeout,
                source_override="deep_agent_orchestrator",
                workflow_name_override=workflow_name,
                can_wait=False,  # this stream ends with the request, so no answer could continue it
            ):
                if not chunk.startswith("data: "):
                    continue
                try:
                    event = json.loads(chunk[6:].strip())
                except (json.JSONDecodeError, IndexError):
                    continue

                event_type = event.get("type", "")
                if event_type == "chunk":
                    content = event.get("content", "")
                    step_text_parts.append(content)
                elif event_type == "thinking":
                    thinking_parts.append(event.get("content", ""))
                elif event_type == "tool_call":
                    tools_were_called = True
                    yield _sse_event({
                        "type": "tool_call",
                        "name": event.get("name", ""),
                        "step": step_num,
                    })
                elif event_type == "tool_result":
                    yield _sse_event({
                        "type": "tool_result",
                        "name": event.get("name", ""),
                        "step": step_num,
                    })
                elif event_type == "done":
                    done_response = event.get("response", "")
                elif event_type == "error":
                    yield _sse_event({
                        "type": "step_error",
                        "step": step_num,
                        "content": STEP_FAILED_MESSAGE,
                    })
                elif event_type == "terminated":
                    timed_out = True

        except asyncio.TimeoutError:
            timed_out = True
            logger.warning(
                "Deep agent step %d (%s) timed out after %ds",
                step_num, agent_name, step_timeout,
            )
        except Exception as exc:
            logger.error(
                "Deep agent step %d (%s) failed: %s",
                step_num, agent_name, type(exc).__name__,
            )
            yield _sse_event({
                "type": "step_error",
                "step": step_num,
                "content": STEP_FAILED_MESSAGE,
            })

    if timed_out:
        partial = "".join(step_text_parts) or "".join(thinking_parts) or ""
        if len(partial) > _PARTIAL_OUTPUT_THRESHOLD:
            raw_result = partial
            timeout_note = f"(Step timed out after {step_timeout}s — partial output shown)\n\n{raw_result}"
            yield _sse_event({
                "type": "step_done",
                "step": step_num,
                "result": timeout_note,
                "raw_output": raw_result,
                "timed_out": True,
            })
            yield f"__meta__:{json.dumps({'raw_result': raw_result, 'summary': timeout_note, 'clarification': None})}"
            return

        timeout_msg = (
            f"Step timed out after {step_timeout}s."
            + (f" Partial output: {partial[:500]}" if partial else "")
        )
        yield _sse_event({
            "type": "step_error",
            "step": step_num,
            "content": timeout_msg,
        })
        yield f"__meta__:{json.dumps({'raw_result': timeout_msg, 'summary': '', 'clarification': None})}"
        return

    raw_result = "".join(step_text_parts)
    if not raw_result and done_response:
        raw_result = done_response
    if not raw_result and thinking_parts:
        raw_result = "".join(thinking_parts)
    raw_result = raw_result or "(no output)"

    clarification = await _detect_step_clarification(llm, raw_result)
    if clarification:
        yield _sse_event({
            "type": "step_clarification",
            "step": step_num,
            "agent_name": agent_name,
            "message": clarification["message"],
            "questions": clarification["questions"],
            "raw_output": raw_result,
        })
        yield f"__meta__:{json.dumps({'raw_result': raw_result, 'summary': '', 'clarification': clarification})}"
        return

    if _detect_incomplete_step(raw_result, tools_were_called):
        error_msg = (
            f"Step {step_num} ({agent_name}) ended without performing any actions. "
            f"The agent indicated intent to proceed but did not invoke any tools."
        )
        logger.warning("Incomplete deep-agent step detected: %s", error_msg)
        yield _sse_event({"type": "step_error", "step": step_num, "content": error_msg})
        yield f"__meta__:{json.dumps({'raw_result': raw_result, 'summary': '', 'clarification': None})}"
        return

    yield _sse_event({
        "type": "step_done",
        "step": step_num,
        "result": raw_result,
        "raw_output": raw_result,
    })
    yield f"__meta__:{json.dumps({'raw_result': raw_result, 'summary': raw_result})}"


async def stream_execute(
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str = "",
    start_from_step: int = 1,
    prior_context: str = "",
    origin: str | None = None,
) -> AsyncIterator[str]:
    """Execute an approved plan step-by-step, streaming progress.

    All agent calls trace under a single parent span in the
    ``main-agentic-input`` Phoenix project.  Each step emits
    ``step_done`` with both a summary and the full ``raw_output``.

    If an agent asks for clarification the stream emits
    ``step_clarification`` and stops.  The frontend should call
    ``stream_resume_execute`` with the user's answer to continue.

    Parameters
    ----------
    start_from_step : int
        1-based step number to start (or resume) from.
    prior_context : str
        Accumulated context from previous steps when resuming.
    origin : str | None
        Caller context for observability naming.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow.run_event_stream import mark_plan_begun

    run_id = uuid.uuid4().hex  # nobody is told it, so nobody can stop it
    workflow_name = _resolve_workflow_name(origin)
    thread_id = waiting_steps.plan_thread(conversation_id)

    steps = plan.get("steps", [])
    if not steps:
        yield _sse_event({"type": "error", "content": "Plan has no steps to execute."})
        yield _sse_event({"type": "done", "summary": ""})
        return

    exec_started_at = datetime.now(UTC)
    await activity_manager.log_event(
        thread_id=thread_id,
        workflow_name=workflow_name,
        source="deep_agent_orchestrator",
        event_type="workflow_started",
        actor_name="deep_agent_executor",
        started_at=exec_started_at,
    )

    tracer = _get_tracer()
    project_name = get_main_agentic_input_project_name()

    llm = None
    llm_cfg: dict[str, Any] = {}
    try:
        llm, llm_cfg = await _get_llm_with_fallback()
    except Exception as exc:
        logger.warning("Could not init LLM for step summarization: %s", type(exc).__name__)

    step_summaries: list[str] = []
    accumulated_context = prior_context or (
        f"Original request: {original_intent}\n" if original_intent else ""
    )

    try:
        await mark_plan_begun(thread_id, run_id)
        with project_scope(project_name):
            exec_span_ctx = (
                tracer.start_as_current_span(
                    "deep-agent-execute",
                    attributes={
                        _SPAN_KIND_ATTR: "CHAIN",
                        "deep_agent.conversation_id": conversation_id,
                        "deep_agent.user_id": user_id,
                        "deep_agent.phase": "execution",
                        "deep_agent.total_steps": len(steps),
                        "deep_agent.start_from_step": start_from_step,
                    },
                )
                if tracer
                else _noop_span()
            )
            with exec_span_ctx:
                for step in steps:
                    step_num = step.get("step_number", 0)
                    agent_name = step.get("agent_name", "Unknown")

                    if step_num < start_from_step:
                        continue

                    meta: dict[str, Any] = {}
                    async for event_str in _run_step(
                        step,
                        accumulated_context=accumulated_context,
                        user_id=user_id,
                        project_name=project_name,
                        tracer=tracer,
                        llm=llm,
                        workflow_name=workflow_name,
                    ):
                        if event_str.startswith("__meta__:"):
                            meta = json.loads(event_str[9:])
                        else:
                            yield event_str

                    raw_result = meta.get("raw_result", "(no output)")
                    summary = meta.get("summary", "")
                    accumulated_context += (
                        f"\nResult from step {step_num} ({agent_name}): "
                        f"{raw_result[:4000]}\n"
                    )

                    if summary:
                        step_summaries.append(
                            f"Step {step_num} ({agent_name}): {summary}"
                        )

                    if meta.get("clarification"):
                        remaining_steps = [
                            s for s in steps if s.get("step_number", 0) > step_num
                        ]
                        # Another run that paused here may have been stopped: the answer is not for that one.
                        await waiting_steps.begin_pause(
                            run_id, plan, conversation_id, user_id, origin, step_num,
                        )
                        yield _sse_event({
                            "type": "execution_paused",
                            "paused_at_step": step_num,
                            "remaining_steps": remaining_steps,
                            "accumulated_context": accumulated_context,
                        })
                        await activity_manager.log_event(
                            thread_id=thread_id,
                            workflow_name=workflow_name,
                            source="deep_agent_orchestrator",
                            event_type="workflow_interrupted",
                            finished_at=datetime.now(UTC),
                        )
                        return

    except Exception as exc:
        logger.error("Deep agent stream_execute failed: %s", type(exc).__name__)
        yield _sse_event({"type": "error", "content": PLAN_FAILED_MESSAGE})
        await activity_manager.log_event(
            thread_id=thread_id,
            workflow_name=workflow_name,
            source="deep_agent_orchestrator",
            event_type="workflow_error",
            finished_at=datetime.now(UTC),
        )
        yield _sse_event({"type": "done", "summary": ""})
        return

    total_steps = len(steps)
    executed_count = len(step_summaries)
    completion_note = (
        f"All {total_steps} steps completed."
        if executed_count >= total_steps
        else f"Completed {executed_count} of {total_steps} steps."
    )

    await activity_manager.log_event(
        thread_id=thread_id,
        workflow_name=workflow_name,
        source="deep_agent_orchestrator",
        event_type="workflow_completed",
        finished_at=datetime.now(UTC),
    )

    yield _sse_event({
        "type": "done",
        "summary": completion_note,
        "step_count": total_steps,
        "completed_count": executed_count,
    })


async def stream_resume_execute(
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str,
    resume_from_step: int,
    user_answer: str,
    prior_context: str = "",
    origin: str | None = None,
) -> AsyncIterator[str]:
    """Resume execution after a step asked for clarification.

    Re-runs the paused step with the user's answer appended to the
    accumulated context, then continues with remaining steps. An answer to a
    plan that the user stopped is refused.
    """
    from app.features.agents import waiting_steps

    try:
        await waiting_steps.take_pause(uuid.uuid4().hex, plan, conversation_id, resume_from_step)
    except ConversationRefusedError as exc:
        refused, code = exc.message, code_of(exc)
    except Exception as exc:
        logger.error("Question of a plan not checked: conversation=%s error=%s", conversation_id, type(exc).__name__)
        refused, code = QuestionNotReadError().message, {}
    else:
        refused = ""
    if refused:
        yield _sse_event({"type": "error", "content": refused, **code})
        yield _sse_event({"type": "done", "summary": ""})
        return

    enriched_context = prior_context
    if user_answer:
        enriched_context += f"\nUser provided additional information: {user_answer}\n"

    async for event_str in stream_execute(
        plan=plan,
        conversation_id=conversation_id,
        user_id=user_id,
        original_intent=original_intent,
        start_from_step=resume_from_step,
        prior_context=enriched_context,
        origin=origin,
    ):
        yield event_str


# ---------------------------------------------------------------------------
# Worker-based execution (publishes events to Redis Streams)
# ---------------------------------------------------------------------------


async def _run_step_to_stream(
    run_id: str,
    step: dict[str, Any],
    *,
    thread_id: str,
    accumulated_context: str,
    user_id: str,
    project_name: str,
    tracer: Any,
    llm: Any | None,
    waits_for: dict[str, Any],
    response: str | None = None,
    begun_id: str | None = None,
    workflow_name: str = "Deep Agent",
) -> dict[str, Any]:
    """Execute a single plan step and publish events to a Redis Stream.

    ``waits_for`` is what continues the plan when the step needs a reviewer.
    ``response`` is the result of a step that was done after such an answer:
    then nothing runs and the app is only told.

    From here on the plan counts as begun, so no retry of its job repeats it.
    ``begun_id`` is the mark of that job when the run had begun before it.

    Returns a metadata dict with ``raw_result``, ``summary``, and
    optionally ``clarification`` so the caller can update accumulated context.
    With ``waiting`` the step is not over, with ``failed`` the plan cannot go on.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow import pause_gate
    from app.features.workflow.agent_tester import run_standalone_agent_stream
    from app.features.workflow.run_event_stream import mark_begun, publish_event

    await mark_begun(begun_id or run_id, thread_id)
    step_num = step.get("step_number", 0)
    agent_id = step.get("agent_id", "")
    agent_name = step.get("agent_name", "Unknown")
    description = step.get("description", "")
    expected_input = step.get("expected_input", "")

    if response is not None:
        return await _report_step(run_id, step_num, agent_name, response or "(no output)", True, llm)

    await pause_gate.set_open_step(run_id, step_num)
    await publish_event(run_id, {
        "type": "step_start",
        "step": step_num,
        "agent_name": agent_name,
        "description": description,
    })

    message = expected_input or description
    if accumulated_context:
        message = f"{accumulated_context}\nCurrent task: {message}"

    step_text_parts: list[str] = []
    thinking_parts: list[str] = []
    done_response: str = ""
    tools_were_called: bool = False
    question: dict[str, Any] | None = None
    may_wait = False
    went_wrong = False

    step_span_ctx = (
        tracer.start_as_current_span(
            f"step-{step_num}-{agent_name}",
            attributes={
                _SPAN_KIND_ATTR: "AGENT",
                "deep_agent.step": step_num,
                "deep_agent.agent_id": agent_id,
                "deep_agent.agent_name": agent_name,
            },
        )
        if tracer
        else _noop_span()
    )
    timed_out = False
    step_timeout = _get_step_timeout()

    with step_span_ctx:
        try:
            async for chunk in run_standalone_agent_stream(
                agent_id=agent_id,
                message=message,
                requester_user_id=user_id,
                project_name_override=project_name,
                timeout_seconds=step_timeout,
                source_override="deep_agent_orchestrator",
                workflow_name_override=workflow_name,
                waits_for=waits_for,
            ):
                if not chunk.startswith("data: "):
                    continue
                try:
                    event = json.loads(chunk[6:].strip())
                except (json.JSONDecodeError, IndexError):
                    continue

                event_type = event.get("type", "")
                if event_type == "chunk":
                    content = event.get("content", "")
                    step_text_parts.append(content)
                elif event_type == "thinking":
                    thinking_parts.append(event.get("content", ""))
                elif event_type == "tool_call":
                    tools_were_called = True
                    await publish_event(run_id, {
                        "type": "tool_call",
                        "name": event.get("name", ""),
                        "step": step_num,
                    })
                elif event_type == "tool_result":
                    await publish_event(run_id, {
                        "type": "tool_result",
                        "name": event.get("name", ""),
                        "step": step_num,
                    })
                elif event_type == "done":
                    done_response = event.get("response", "")
                elif event_type == "interrupt":
                    question = event
                elif event_type == "error":
                    went_wrong, may_wait = True, bool(event.get("may_wait"))
                    await publish_event(run_id, {
                        "type": "step_error",
                        "step": step_num,
                        "content": event.get("message", "Agent error"),
                    })
                elif event_type == "terminated":
                    timed_out = True

        except asyncio.TimeoutError:
            timed_out = True
            logger.warning(
                "Deep agent step %d (%s) timed out after %ds",
                step_num, agent_name, step_timeout,
            )
        except Exception as exc:
            logger.error(
                "Deep agent step %d (%s) failed: %s",
                step_num, agent_name, type(exc).__name__,
            )
            went_wrong = True
            await publish_event(run_id, {
                "type": "step_error",
                "step": step_num,
                "content": STEP_FAILED_MESSAGE,
            })

    if question:
        failed = await waiting_steps.begin_waiting(waits_for, question)
        return {"failed": failed} if failed else {"waiting": True}
    if may_wait:
        return {"failed": waiting_steps.NOT_KNOWN}
    if timed_out or went_wrong:
        # The plan goes on. The agent may have asked all the same, just before it was cut off.
        await waiting_steps.close_questions(run_id, "plan_went_on", waiting_steps.WENT_ON)

    if timed_out:
        partial = "".join(step_text_parts) or "".join(thinking_parts) or ""
        if len(partial) > _PARTIAL_OUTPUT_THRESHOLD:
            raw_result = partial
            timeout_note = f"(Step timed out after {step_timeout}s — partial output shown)\n\n{raw_result}"
            await publish_event(run_id, {
                "type": "step_done",
                "step": step_num,
                "result": timeout_note,
                "raw_output": raw_result,
                "timed_out": True,
            })
            return {"raw_result": raw_result, "summary": timeout_note, "clarification": None}

        timeout_msg = (
            f"Step timed out after {step_timeout}s."
            + (f" Partial output: {partial[:500]}" if partial else "")
        )
        await publish_event(run_id, {
            "type": "step_error",
            "step": step_num,
            "content": timeout_msg,
        })
        return {"raw_result": timeout_msg, "summary": "", "clarification": None}

    raw_result = "".join(step_text_parts)
    if not raw_result and done_response:
        raw_result = done_response
    if not raw_result and thinking_parts:
        raw_result = "".join(thinking_parts)
    return await _report_step(
        run_id, step_num, agent_name, raw_result or "(no output)", tools_were_called, llm,
    )


async def _report_step(
    run_id: str, step_num: int, agent_name: str, raw_result: str, tools_were_called: bool, llm: Any | None,
) -> dict[str, Any]:
    """Tell the app how a step ended. Returns what ``_run_step_to_stream`` does."""
    from app.features.workflow.run_event_stream import publish_event

    clarification = await _detect_step_clarification(llm, raw_result)
    if clarification:
        await publish_event(run_id, {
            "type": "step_clarification",
            "step": step_num,
            "agent_name": agent_name,
            "message": clarification["message"],
            "questions": clarification["questions"],
            "raw_output": raw_result,
        })
        return {"raw_result": raw_result, "summary": "", "clarification": clarification}

    if _detect_incomplete_step(raw_result, tools_were_called):
        error_msg = (
            f"Step {step_num} ({agent_name}) ended without performing any actions. "
            f"The agent indicated intent to proceed but did not invoke any tools."
        )
        logger.warning("Incomplete deep-agent step detected: %s", error_msg)
        await publish_event(run_id, {
            "type": "step_error",
            "step": step_num,
            "content": error_msg,
        })
        return {"raw_result": raw_result, "summary": "", "clarification": None}

    await publish_event(run_id, {
        "type": "step_done",
        "step": step_num,
        "result": raw_result,
        "raw_output": raw_result,
    })
    return {"raw_result": raw_result, "summary": raw_result, "clarification": None}


async def end_run(run_id: str, error: str | None, note: str = "") -> None:
    """Close the questions of a run and end its stream: with ``error``, or as stopped by the user without one.

    ``note`` is what the user reads about the stop.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow import pause_gate
    from app.features.workflow.run_event_stream import publish_event

    if error is None:
        await waiting_steps.close_questions(run_id, "plan_stopped")
        await publish_event(run_id, {"type": "terminated", "message": f"Run cancelled by user. {note}".rstrip()})
        try:
            await pause_gate.set_plan_run(run_id, stopped=True)
        except Exception as exc:
            logger.error("Stop of a plan not stored: run=%s error=%s", run_id, type(exc).__name__)
    else:
        await waiting_steps.close_questions(run_id)
        await publish_event(run_id, {"type": "error", "content": error})


async def _record_failed_execution(
    run_id: str, conversation_id: str, user_id: str, workflow_name: str, error: str,
) -> None:
    """Show a failed run to the app: its stream, the conversation and Live Runs. Its questions are closed."""
    from app.features.agents import waiting_steps

    await end_run(run_id, error)
    await _persist_message(
        conversation_id, "system",
        f"Execution failed: {error[:500]}",
        "execution_done",
        {"error": True, "run_id": run_id},
    )
    await _update_conversation_status(conversation_id, user_id, "failed")
    await activity_manager.log_event(
        thread_id=waiting_steps.plan_thread(conversation_id),
        workflow_name=workflow_name,
        source="deep_agent_orchestrator",
        event_type="workflow_error",
        finished_at=datetime.now(UTC),
    )


async def _record_stopped_execution(
    run_id: str, conversation_id: str, user_id: str, workflow_name: str, note: str = "",
) -> dict[str, Any]:
    """Show a run that the user stopped to the app, as ``_record_failed_execution`` does. ``note`` is for the user.

    The route and the job may both do this. The user is told once. When the
    conversation has a newer plan, it and Live Runs show that one and stay as they
    are; only a ``note`` is still added.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow import stop
    from app.features.workflow.run_event_stream import has_newer_plan

    thread_id = waiting_steps.plan_thread(conversation_id)
    newer = await has_newer_plan(thread_id, run_id)
    told = await _is_stop_told(run_id)
    if not told:
        await end_run(run_id, None, note)
    if not told and (note or not newer):
        await _persist_message(
            conversation_id, "system", f"Run was cancelled by user. {note}".rstrip(), "execution_done",
            {"run_id": run_id},
        )
    if not newer:
        await _update_conversation_status(conversation_id, user_id, "failed")
        await stop.record_stop(thread_id, workflow_name=workflow_name, source="deep_agent_orchestrator")
    return dict(_STOPPED)


_STOPPED = {"status": "terminated", "detail": "Run cancelled by user."}


async def _is_stop_told(run_id: str) -> bool:
    """Whether the app was told that the user stopped this run, also when its stream is gone since."""
    from app.features.workflow import pause_gate
    from app.features.workflow.run_event_stream import get_run_status

    if last := await get_run_status(run_id):
        return last["status"] == "terminated"
    return bool((await pause_gate.plan_run(run_id)).get("stopped"))


async def _end_stopped(
    run_id: str, conversation_id: str, user_id: str, workflow_name: str,
) -> dict[str, Any]:
    """End a run that the user stopped, from its own job: also what it began to wait for meanwhile."""
    from app.features.workflow import stop

    if await stop.stop_plan(run_id) is stop.Outcome.ENDED:
        return dict(_STOPPED)
    return await _record_stopped_execution(run_id, conversation_id, user_id, workflow_name)


async def record_stopped_execution(
    run_id: str, conversation_id: str, user_id: str, origin: str | None, note: str = "",
) -> None:
    """Record that the user stopped a plan while no job was at work on it."""
    await _record_stopped_execution(run_id, conversation_id, user_id, _resolve_workflow_name(origin), note)


async def record_interrupted_resume(
    run_id: str, conversation_id: str, user_id: str, origin: str | None, message: str,
) -> None:
    """Record a run or resume that was cut off from outside, as a failed one is recorded."""
    await _record_failed_execution(
        run_id, conversation_id, user_id, _resolve_workflow_name(origin), message,
    )


async def execute_plan_to_stream(
    run_id: str,
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str = "",
    start_from_step: int = 1,
    prior_context: str = "",
    origin: str | None = None,
    step_response: str | None = None,
    completed_before: int = 0,
    begun_id: str | None = None,
) -> dict[str, Any]:
    """Execute an approved plan and publish events to a Redis Stream.

    With ``step_response`` the first step has been done already, with this
    result, after ``completed_before`` others. For ``begun_id`` see ``_run_step_to_stream``.

    Called by the arq worker so execution runs independently of any HTTP
    connection. The frontend subscribes to the stream for real-time updates.

    Returns a result dict with status and summary.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow.run_event_stream import (
        add_plan_run,
        mark_plan_begun,
        publish_event,
        run_until_stopped,
        was_stopped,
    )

    workflow_name = _resolve_workflow_name(origin)
    thread_id = waiting_steps.plan_thread(conversation_id)

    steps = plan.get("steps", [])
    if not steps:
        await publish_event(run_id, {"type": "error", "content": "Plan has no steps to execute."})
        await publish_event(run_id, {"type": "done", "summary": ""})
        return {"status": "error", "detail": "Plan has no steps to execute."}

    if await was_stopped(run_id):  # maybe long ago: the conversation may have a newer plan
        if await _is_stop_told(run_id):
            return dict(_STOPPED)
        return await _end_stopped(run_id, conversation_id, user_id, workflow_name)

    exec_started_at = datetime.now(UTC)
    await add_plan_run(thread_id, run_id)
    await mark_plan_begun(thread_id, run_id)
    await _update_conversation_status(conversation_id, user_id, "executing")
    await activity_manager.log_event(
        thread_id=thread_id,
        workflow_name=workflow_name,
        source="deep_agent_orchestrator",
        event_type="workflow_started",
        actor_name="deep_agent_executor",
        started_at=exec_started_at,
    )

    tracer = _get_tracer()
    project_name = get_main_agentic_input_project_name()

    llm = None
    llm_cfg: dict[str, Any] = {}
    try:
        llm, llm_cfg = await _get_llm_with_fallback()
    except Exception as exc:
        logger.warning("Could not init LLM for step summarization: %s", type(exc).__name__)

    step_summaries: list[str] = []
    accumulated_context = prior_context or (
        f"Original request: {original_intent}\n" if original_intent else ""
    )

    try:
        with project_scope(project_name):
            exec_span_ctx = (
                tracer.start_as_current_span(
                    "deep-agent-execute",
                    attributes={
                        _SPAN_KIND_ATTR: "CHAIN",
                        "deep_agent.conversation_id": conversation_id,
                        "deep_agent.user_id": user_id,
                        "deep_agent.phase": "execution",
                        "deep_agent.total_steps": len(steps),
                        "deep_agent.start_from_step": start_from_step,
                        "deep_agent.run_id": run_id,
                    },
                )
                if tracer
                else _noop_span()
            )
            with exec_span_ctx:
                for step in steps:
                    step_num = step.get("step_number", 0)
                    agent_name = step.get("agent_name", "Unknown")

                    if step_num < start_from_step:
                        continue

                    try:
                        meta = await run_until_stopped(run_id, _run_step_to_stream(
                            run_id,
                            step,
                            thread_id=thread_id,
                            accumulated_context=accumulated_context,
                            user_id=user_id,
                            project_name=project_name,
                            tracer=tracer,
                            llm=llm,
                            waits_for={
                                "run_id": run_id, "plan": plan, "conversation_id": conversation_id,
                                "user_id": user_id, "original_intent": original_intent, "origin": origin,
                                "step_number": step_num, "agent_name": agent_name, "context": accumulated_context,
                                "completed": completed_before + len(step_summaries),
                            },
                            response=step_response if step_num == start_from_step else None,
                            begun_id=begun_id,
                            workflow_name=workflow_name,
                        ))
                    except RunStoppedError:
                        return await _end_stopped(run_id, conversation_id, user_id, workflow_name)

                    if meta.get("failed"):
                        await _record_failed_execution(
                            run_id, conversation_id, user_id, workflow_name, meta["failed"],
                        )
                        return {"status": "error", "detail": meta["failed"]}
                    if meta.get("waiting"):
                        if await was_stopped(run_id):  # nobody reads the flag after this
                            return await _end_stopped(run_id, conversation_id, user_id, workflow_name)
                        await activity_manager.log_event(
                            thread_id=thread_id,
                            workflow_name=workflow_name,
                            source="deep_agent_orchestrator",
                            event_type="workflow_interrupted",
                            finished_at=datetime.now(UTC),
                        )
                        return {"status": "waiting", "waiting_at_step": step_num}

                    raw_result = meta.get("raw_result", "(no output)")
                    summary = meta.get("summary", "")
                    accumulated_context += (
                        f"\nResult from step {step_num} ({agent_name}): "
                        f"{raw_result[:4000]}\n"
                    )

                    await _persist_step_result(
                        conversation_id, step_num, agent_name, meta,
                    )

                    if summary:
                        step_summaries.append(
                            f"Step {step_num} ({agent_name}): {summary}"
                        )

                    if meta.get("clarification"):
                        remaining_steps = [
                            s for s in steps if s.get("step_number", 0) > step_num
                        ]
                        await waiting_steps.close_questions(run_id)  # the answer starts a run of its own
                        await waiting_steps.begin_pause(
                            run_id, plan, conversation_id, user_id, origin, step_num,
                        )
                        await publish_event(run_id, {
                            "type": "execution_paused",
                            "paused_at_step": step_num,
                            "remaining_steps": remaining_steps,
                            "accumulated_context": accumulated_context,
                        })
                        if await was_stopped(run_id):  # nobody reads the flag after this
                            return await _end_stopped(run_id, conversation_id, user_id, workflow_name)
                        await activity_manager.log_event(
                            thread_id=thread_id,
                            workflow_name=workflow_name,
                            source="deep_agent_orchestrator",
                            event_type="workflow_interrupted",
                            finished_at=datetime.now(UTC),
                        )
                        return {"status": "paused", "paused_at_step": step_num}

    except Exception as exc:
        logger.error("Deep agent execute_plan_to_stream failed: %s", type(exc).__name__)
        reason = text_for_people(exc)
        await _record_failed_execution(run_id, conversation_id, user_id, workflow_name, reason)
        return {"status": "error", "detail": reason}

    total_steps = len(steps)
    executed_count = completed_before + len(step_summaries)
    completion_note = (
        f"All {total_steps} steps completed."
        if executed_count >= total_steps
        else f"Completed {executed_count} of {total_steps} steps."
    )
    await waiting_steps.close_questions(run_id)
    await publish_event(run_id, {
        "type": "done",
        "summary": completion_note,
        "step_count": total_steps,
        "completed_count": executed_count,
    })
    await _persist_message(
        conversation_id, "assistant",
        completion_note,
        "execution_done",
        {"step_count": total_steps, "completed_count": executed_count, "run_id": run_id},
    )
    await _update_conversation_status(conversation_id, user_id, "completed")
    await activity_manager.log_event(
        thread_id=thread_id,
        workflow_name=workflow_name,
        source="deep_agent_orchestrator",
        event_type="workflow_completed",
        finished_at=datetime.now(UTC),
    )
    return {"status": "completed", "summary": completion_note}


async def resume_execute_to_stream(
    run_id: str,
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str,
    resume_from_step: int,
    user_answer: str,
    prior_context: str = "",
    origin: str | None = None,
    step_response: str | None = None,
    completed_before: int = 0,
    begun_id: str | None = None,
) -> dict[str, Any]:
    """Resume execution on the worker after a step asked for clarification, or for a reviewer.

    Publishes events to a Redis Stream so the frontend can subscribe. For
    ``step_response`` and what comes with it see ``execute_plan_to_stream``.
    ``QuestionStoppedError`` when the plan that asked the user was stopped.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow.run_event_stream import was_stopped

    if step_response is None and not await was_stopped(run_id):  # a stopped run says so itself
        await waiting_steps.take_pause(run_id, plan, conversation_id, resume_from_step)
    enriched_context = prior_context
    if user_answer:
        enriched_context += f"\nUser provided additional information: {user_answer}\n"

    return await execute_plan_to_stream(
        run_id=run_id,
        plan=plan,
        conversation_id=conversation_id,
        user_id=user_id,
        original_intent=original_intent,
        start_from_step=resume_from_step,
        prior_context=enriched_context,
        origin=origin,
        step_response=step_response,
        completed_before=completed_before,
        begun_id=begun_id,
    )
