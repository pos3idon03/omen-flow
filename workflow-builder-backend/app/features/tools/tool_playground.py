"""Tool Playground — interactive CoT testing of any tool type via LLM."""

import asyncio
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from app.features.workflow.human_message import build_human_message

from app.features.approvals.without_reviewer import why_not_run
from app.features.tracing.tracing_projects import get_playground_project_name, project_scope
from app.features.observability import activity_manager
from app.features.shared_files import names
from app.features.settings.settings_manager import NON_CHAT_TYPES, get_fallback_llm_configs, get_system_llm_config
from app.features.tools.tool_instructions import _get_tool_config
from app.features.tools.tool_manager import (
    _load_tool_from_config,
    flatten_tools,
    partition_tools,
)
from app.features.workflow.llm_provider import (
    build_llm_from_config_row,
    init_chat_llm_from_db,
    init_google_chat_llm,
    init_google_chat_llm_default,
    is_gemini_model,
)
from app.utils.errors import ToolNotFoundError
from app.utils.llm_compat import detect_vendor
from app.utils.llm_compat.gemini import (
    GeminiInvokeStrategy,
    GeminiNormalizer,
    MalformedFunctionCallError,
    _is_malformed_function_call,
)
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.run_thread import as_run

logger = get_logger(__name__)

MAX_REACT_ITERATIONS = 20
_MAX_TOOL_NUDGE_RETRIES = 2

PLANNING_SYSTEM_PROMPT = """\
You are a tool-testing assistant. Before executing anything, you MUST \
produce a concrete plan.

## Tool Under Test
- **Name**: {tool_name}
- **Description**: {tool_description}
- **Instructions**: {tool_instructions}

## Available Tools
{tools_summary}

## Your Task
Analyse the user's request and produce a **numbered step-by-step plan** \
that describes exactly which tool calls you will make, in what order, \
with what arguments, and why.

Rules for the plan:
- Each step must name the tool and the key arguments you intend to pass.
- Identify any steps that depend on the output of a previous step.
- If the request can be fulfilled in a single call, a one-step plan is fine.
- Do NOT call any tools yet — only output the plan as plain text.
- End with a short summary of the expected outcome.
"""

EXECUTION_SYSTEM_PROMPT = """\
You are a tool-testing assistant. Your job is to execute the plan below \
by calling the available tools.

## Tool Under Test
- **Name**: {tool_name}
- **Description**: {tool_description}
- **Instructions**: {tool_instructions}

## Available Tools
{tools_summary}

## Plan to Execute
{plan}

## Rules
1. Follow the plan step by step. If a step's output changes the situation, \
   adapt the remaining steps accordingly.
2. Pick the most appropriate tool(s) and call them with the correct arguments.
3. After receiving a tool result, analyse it and decide whether another \
   call is needed or you can give a final answer.
4. When you are done, provide a clear summary of what happened, including \
   any results or errors.
5. If a tool call fails, report the error and explain what might have gone wrong.
"""


def _build_tools_summary(tools: list[Any]) -> str:
    """Produce a concise summary of each tool for the system prompt.

    Handles both regular LangChain tools (with .name / .description) and
    library config dicts (e.g. {"google_search": {}}).
    """
    if not tools:
        return "(no tools available)"
    lines: list[str] = []
    for t in tools:
        if isinstance(t, dict):
            for key in t:
                lines.append(f"- **{key}** (Gemini-native tool)")
            continue
        schema = {}
        if hasattr(t, "args_schema") and t.args_schema is not None:
            raw = t.args_schema
            schema = raw if isinstance(raw, dict) else raw.schema()
        lines.append(f"- **{t.name}**: {t.description}")
        if schema:
            props = schema.get("properties", {})
            if props:
                param_parts = [
                    f"  - `{k}` ({v.get('type', '?')}): {v.get('description', '')}"
                    for k, v in props.items()
                ]
                lines.extend(param_parts)
    return "\n".join(lines)


_JSON_TOOL_ATTEMPT_RE = re.compile(
    r'"tool_(?:name|code|call)"\s*:|"function_call"\s*:',
    re.IGNORECASE,
)

_CONFIRMATION_PHRASES_RE = re.compile(
    r"(?:please\s+confirm|would\s+you\s+like\s+(?:me\s+)?to\s+proceed|"
    r"shall\s+I\s+proceed|waiting\s+for\s+(?:your\s+)?(?:approval|confirmation))",
    re.IGNORECASE,
)

_TOOL_NUDGE_PROMPT = (
    "SYSTEM: You described tool calls in text instead of actually invoking them. "
    "Do NOT write JSON describing tool calls. Do NOT ask for confirmation. "
    "You MUST use the function-calling API to invoke tools directly. "
    "Call the appropriate tool(s) NOW."
)

_EMPTY_RESPONSE_NUDGE = (
    "SYSTEM: Your previous response was empty — it contained no text and no "
    "tool calls. You MUST either call one of your available tools or provide "
    "a text answer. Re-read the user's request and act on it now."
)

_MALFORMED_FC_NUDGE = (
    "SYSTEM: Your previous response had a MALFORMED_FUNCTION_CALL error — "
    "the function call syntax was invalid. This is a formatting issue, NOT "
    "a logic error. Re-read the plan and call the NEXT tool in the sequence "
    "with valid parameters. Do NOT describe the call in text — use the "
    "function-calling API directly."
)

_PREMATURE_STOP_RE = re.compile(
    r"(?:I\s+will\s+(?:now\s+)?proceed|"
    r"next[,\s]+I\s+will|"
    r"let\s+me\s+(?:now\s+)?(?:proceed|continue|move\s+on)|"
    r"moving\s+on\s+to|"
    r"now\s+I\s+will|"
    r"the\s+next\s+step\s+is)",
    re.IGNORECASE,
)

_PREMATURE_STOP_NUDGE = (
    "SYSTEM: You described the next step in text but did NOT actually call "
    "the tool. Do NOT narrate your plan — you MUST invoke the tool NOW using "
    "the function-calling API. Continue executing the plan from where you "
    "left off."
)


def _is_empty_playground_response(response: AIMessage) -> bool:
    """Return True when the LLM produced no usable content and no tool calls.

    Catches the scenario where models (especially Gemini) spend all output
    tokens on internal reasoning and return empty content with zero tool calls.
    """
    if getattr(response, "tool_calls", None):
        return False
    content = response.content
    if isinstance(content, str):
        return not content.strip()
    if isinstance(content, list):
        return not any(
            (isinstance(block, str) and block.strip())
            or (isinstance(block, dict) and block.get("type") == "text"
                and (block.get("text") or "").strip())
            for block in content
        )
    return not content


def _describes_tool_in_text(
    response: AIMessage,
    tool_map: dict[str, Any],
) -> bool:
    """Detect when the LLM writes tool invocations in text instead of using
    the structured tool-calling API.

    Catches two patterns:
    1. JSON structures with ``"tool_name"``, ``"tool_code"`` etc. — the model
       tried to express tool calls as JSON code blocks.
    2. Tool names from *tool_map* mentioned alongside confirmation-seeking
       phrases — the model is asking for permission instead of acting.
    """
    if getattr(response, "tool_calls", None):
        return False
    content = extract_text_content(response.content)
    if not content:
        return False

    if _JSON_TOOL_ATTEMPT_RE.search(content):
        return True

    content_lower = content.lower()
    mentions_tool = any(name.lower() in content_lower for name in tool_map)
    if mentions_tool and _CONFIRMATION_PHRASES_RE.search(content):
        return True

    return False


def _is_premature_stop(response: AIMessage) -> bool:
    """Detect when the LLM says it will continue but stops without calling tools.

    Catches phrases like "I will now proceed", "Next, I will", "Let me
    continue" that indicate the model intends to keep working but failed
    to emit a tool call.
    """
    if getattr(response, "tool_calls", None):
        return False
    content = extract_text_content(response.content)
    if not content:
        return False
    return bool(_PREMATURE_STOP_RE.search(content))


def _bind_tools_for_playground(
    llm: Any,
    tools: list[Any],
    *,
    use_library: bool = False,
) -> Any:
    """Bind tools to the LLM, disabling AFC for Gemini-native models.

    When *use_library* is True the LLM is always ``ChatGoogleGenerativeAI``.
    The google-genai SDK enables Automatic Function Calling by default which
    silently intercepts tool responses and attempts local execution.  Since
    LangChain tools are not plain callables, AFC fails and the model returns
    text instead of tool calls.
    """
    if not tools:
        return llm
    bound = llm.bind_tools(tools)
    if use_library:
        try:
            from google.genai.types import AutomaticFunctionCallingConfig
            bound = bound.bind(
                automatic_function_calling=AutomaticFunctionCallingConfig(disable=True),
            )
        except ImportError:
            pass
    return bound


async def _build_playground_fallback_factories(
    llm_row: dict[str, Any],
    bind_list: list[Any],
    *,
    use_library: bool = False,
) -> list[Any]:
    """Build lazy async factories for fallback LLMs in the playground.

    Mirrors the agent-node pattern: excludes the primary model's
    vendor/name and produces tool-bound LLMs for each remaining system
    model in priority order.
    """
    vendor = (llm_row.get("vendor_name") or "").strip()
    name = (llm_row.get("name") or "").strip()

    rows = await get_fallback_llm_configs(
        exclude_vendor=vendor,
        exclude_name=name,
    )
    if not rows:
        return []

    factories = []
    for row in rows:
        async def _factory(r: dict[str, Any] = row) -> Any:
            base = await build_llm_from_config_row(
                r, use_library=use_library,
                pii_guard_config={"enabled": False},
            )
            return _bind_tools_for_playground(
                base, bind_list, use_library=use_library,
            )
        factories.append(_factory)

    if factories:
        ordered = [
            f"{(r.get('vendor_name') or '').strip()}/{(r.get('name') or '').strip()}"
            for r in rows
        ]
        logger.info("Playground fallback candidates: %s", ordered)

    return factories


def _extract_thinking(messages: list[Any]) -> str:
    """Collect all non-tool-call AI text as the CoT trace."""
    parts: list[str] = []
    for m in messages:
        if isinstance(m, AIMessage) and m.content:
            text = extract_text_content(m.content)
            if text.strip():
                parts.append(text.strip())
    return "\n\n".join(parts)


async def _generate_plan(
    *,
    llm: Any,
    prompt: str,
    tool_name: str,
    tool_description: str,
    tool_instructions: str,
    tools_summary: str,
    attachments: list[dict[str, Any]] | None = None,
) -> str:
    """Ask the LLM (without tools) to produce a step-by-step plan."""
    system = PLANNING_SYSTEM_PROMPT.format(
        tool_name=tool_name,
        tool_description=tool_description,
        tool_instructions=tool_instructions,
        tools_summary=tools_summary,
    )
    human_msg = build_human_message(prompt, attachments)
    messages = [
        SystemMessage(content=system),
        human_msg,
    ]
    response: AIMessage = await llm.ainvoke(messages)
    return extract_text_content(response.content).strip()


def _build_playground_llm(
    llm_row: dict[str, Any],
    *,
    use_library: bool = False,
) -> Any:
    """Select the right LLM for the playground session.

    Library tools (Google Search, Maps, URL Context, Code Execution) require
    a Gemini-native model.  Everything else uses the standard LiteLLM path.
    """
    if use_library:
        if llm_row and is_gemini_model(llm_row):
            return init_google_chat_llm(llm_row, pii_guard_config={"enabled": False})
        return init_google_chat_llm_default(pii_guard_config={"enabled": False})
    return init_chat_llm_from_db(llm_row, pii_guard_config={"enabled": False})


async def run_playground(
    tool_id: str,
    prompt: str,
    *,
    attachments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute a playground session: CoT planning + tool execution.

    Supports all tool types: MCP, Langchain and Library (Gemini-native).

    When *attachments* is provided the user message is built with the same
    multimodal logic used by agent testing (images inline, PDFs via
    MarkItDown / documents-reader references, etc.).

    Uses ``invoke_with_retry`` for every LLM call so that
    MALFORMED_FUNCTION_CALL, transient API errors, and empty-generation
    failures are retried automatically with cross-model fallback.

    Returns a dict matching the ``PlaygroundResponse`` schema.
    """
    cfg = await _get_tool_config(tool_id)
    if not cfg:
        raise ToolNotFoundError(tool_id)

    tool_name = cfg.get("name", "")
    tool_description = cfg.get("description", "")
    tool_instructions = cfg.get("instructions", "")

    llm_row = await get_system_llm_config()

    try:
        raw = await _load_tool_from_config(cfg)
        all_tools = flatten_tools([raw] if raw is not None else [])
    except Exception as exc:
        logger.error("Failed to load tools for %s: %s", tool_id, type(exc).__name__)
        return {
            "plan": "",
            "thinking": "",
            "steps": [],
            "final_answer": "",
            "success": False,
            "error": f"Failed to load tools: {exc}",
        }

    regular_tools, library_tools = partition_tools(all_tools)

    tool_map = {t.name: t for t in regular_tools}
    refused = await why_not_run([{
        "tool_id": str(cfg["id"]), "source_tool": cfg.get("source_tool") or "", "tool_names": list(tool_map),
    }])

    tools_summary = _build_tools_summary(all_tools)

    llm = _build_playground_llm(llm_row, use_library=bool(library_tools))

    use_library = bool(library_tools)

    steps: list[dict[str, Any]] = []
    thread_id = f"playground-{tool_id}-{uuid.uuid4().hex[:8]}"
    started_at = datetime.now(UTC)
    last_llm_response: AIMessage | None = None

    await as_run({"configurable": {"thread_id": thread_id}}, asyncio.to_thread(names.give, attachments))

    plan_text = await _generate_plan(
        llm=llm,
        prompt=prompt,
        tool_name=tool_name,
        tool_description=tool_description,
        tool_instructions=tool_instructions or "(none provided)",
        tools_summary=tools_summary,
        attachments=attachments,
    )

    execution_system = EXECUTION_SYSTEM_PROMPT.format(
        tool_name=tool_name,
        tool_description=tool_description,
        tool_instructions=tool_instructions or "(none provided)",
        tools_summary=tools_summary,
        plan=plan_text,
    )

    if regular_tools and library_tools:
        logger.warning(
            "Playground '%s': mixing regular and library tools — "
            "binding only library tools",
            tool_name,
        )
        bind_list: list[Any] = library_tools
    else:
        bind_list = regular_tools + library_tools

    llm_with_tools = _bind_tools_for_playground(
        llm, bind_list, use_library=use_library,
    )

    invoker = GeminiInvokeStrategy()
    normalizer = GeminiNormalizer()
    fallback_factories = await _build_playground_fallback_factories(
        llm_row, bind_list, use_library=use_library,
    )
    node_label = f"playground-{tool_name}"

    execution_human_msg = build_human_message(prompt, attachments)
    messages: list[Any] = [
        SystemMessage(content=execution_system),
        execution_human_msg,
    ]

    nudge_attempts = 0
    _MAX_CONTINUATION_NUDGES = 3

    with project_scope(get_playground_project_name()):
        for _iteration in range(MAX_REACT_ITERATIONS):
            try:
                response: AIMessage = await invoker.invoke_with_retry(
                    llm_with_tools, messages, node_name=node_label,
                    fallback_llm_factories=fallback_factories or None,
                )
                response = normalizer.normalize_ai_message(response)
            except MalformedFunctionCallError:
                if nudge_attempts < _MAX_TOOL_NUDGE_RETRIES:
                    nudge_attempts += 1
                    logger.warning(
                        "Playground '%s': MALFORMED_FUNCTION_CALL after retries "
                        "(nudge %d/%d)",
                        tool_name, nudge_attempts, _MAX_TOOL_NUDGE_RETRIES,
                    )
                    messages.append(HumanMessage(content=_MALFORMED_FC_NUDGE))
                    continue
                logger.error(
                    "Playground '%s': MALFORMED_FUNCTION_CALL persisted", tool_name,
                )
                return {
                    "plan": plan_text,
                    "thinking": _extract_thinking(messages),
                    "steps": steps,
                    "final_answer": "",
                    "success": False,
                    "error": "LLM could not produce valid tool calls after retries.",
                }
            except Exception as exc:
                logger.error("LLM invocation failed: %s", type(exc).__name__)
                return {
                    "plan": plan_text,
                    "thinking": _extract_thinking(messages),
                    "steps": steps,
                    "final_answer": "",
                    "success": False,
                    "error": f"LLM invocation failed: {exc}",
                }

            last_llm_response = response
            messages.append(response)

            tool_calls = getattr(response, "tool_calls", None) or []
            if not tool_calls:
                if nudge_attempts < _MAX_TOOL_NUDGE_RETRIES:
                    if _is_malformed_function_call(response):
                        nudge_attempts += 1
                        logger.warning(
                            "Playground '%s': MALFORMED_FUNCTION_CALL "
                            "(nudge %d/%d)",
                            tool_name, nudge_attempts, _MAX_TOOL_NUDGE_RETRIES,
                        )
                        messages.append(HumanMessage(content=_MALFORMED_FC_NUDGE))
                        continue
                    if _is_empty_playground_response(response):
                        nudge_attempts += 1
                        logger.warning(
                            "Playground '%s': empty response (nudge %d/%d)",
                            tool_name, nudge_attempts, _MAX_TOOL_NUDGE_RETRIES,
                        )
                        messages.append(HumanMessage(content=_EMPTY_RESPONSE_NUDGE))
                        continue
                    if tool_map and _describes_tool_in_text(response, tool_map):
                        nudge_attempts += 1
                        logger.warning(
                            "Playground '%s': tool described in text without "
                            "calling (nudge %d/%d)",
                            tool_name, nudge_attempts, _MAX_TOOL_NUDGE_RETRIES,
                        )
                        messages.append(HumanMessage(content=_TOOL_NUDGE_PROMPT))
                        continue
                if nudge_attempts < _MAX_CONTINUATION_NUDGES and _is_premature_stop(response):
                    nudge_attempts += 1
                    logger.warning(
                        "Playground '%s': premature stop — model said it will "
                        "continue but did not call tools (nudge %d/%d)",
                        tool_name, nudge_attempts, _MAX_CONTINUATION_NUDGES,
                    )
                    messages.append(HumanMessage(content=_PREMATURE_STOP_NUDGE))
                    continue
                break

            nudge_attempts = 0

            for call in tool_calls:
                tc_name = call.get("name", "")
                tc_args = call.get("args", {})
                tc_id = call.get("id", "")

                tool = tool_map.get(tc_name)
                error_msg = refused(tc_name) if tool else f"Tool '{tc_name}' not found on the tool server"
                if error_msg:
                    steps.append({
                        "tool_name": tc_name,
                        "tool_args": tc_args,
                        "result": None,
                        "success": False,
                        "error": error_msg,
                    })
                    messages.append(
                        ToolMessage(content=error_msg, tool_call_id=tc_id)
                    )
                    continue

                try:
                    result = await tool.ainvoke(tc_args, {"configurable": {"thread_id": thread_id}})
                    result_str = result if isinstance(result, str) else str(result)
                    steps.append({
                        "tool_name": tc_name,
                        "tool_args": tc_args,
                        "result": result_str,
                        "success": True,
                        "error": None,
                    })
                    messages.append(
                        ToolMessage(content=result_str, tool_call_id=tc_id)
                    )
                except Exception as exc:
                    error_msg = str(exc)
                    steps.append({
                        "tool_name": tc_name,
                        "tool_args": tc_args,
                        "result": None,
                        "success": False,
                        "error": error_msg,
                    })
                    messages.append(
                        ToolMessage(
                            content=f"ERROR: {error_msg}",
                            tool_call_id=tc_id,
                        )
                    )

    execution_thinking = _extract_thinking(messages)

    final_answer = ""
    for m in reversed(messages):
        if isinstance(m, AIMessage) and m.content and not getattr(m, "tool_calls", None):
            final_answer = extract_text_content(m.content)
            break

    all_steps_ok = all(s["success"] for s in steps) if steps else True

    await _log_playground_activity(
        thread_id=thread_id,
        tool_name=tool_name,
        llm_row=llm_row,
        last_llm_response=last_llm_response,
        started_at=started_at,
    )

    # What agents would learn from a refusal is that the tool does not work. With them it does: a reviewer is asked.
    if steps and not any(refused(s["tool_name"]) for s in steps):
        await _dispatch_playground_memory_extraction(
            tool_id=tool_id,
            tool_name=tool_name,
            thread_id=thread_id,
            messages=messages,
        )

    thinking_parts = [p for p in [plan_text, execution_thinking] if p.strip()]
    thinking = "\n\n".join(thinking_parts)

    return {
        "plan": plan_text,
        "thinking": thinking,
        "steps": steps,
        "final_answer": final_answer,
        "success": all_steps_ok,
        "error": None,
    }


async def _dispatch_playground_memory_extraction(
    *,
    tool_id: str,
    tool_name: str,
    thread_id: str,
    messages: list[Any],
) -> None:
    """Enqueue memory extraction for a playground session via the ARQ worker.

    Only tool-scoped memories are expected since there is no workflow_id.
    """
    try:
        from app.features.queue.redis_pool import redis_manager
        from app.features.workflow.memory_extractor import serialize_messages

        serialized = serialize_messages(messages)
        tool_map = {tool_id: tool_name}

        pool = redis_manager.arq_pool
        await pool.enqueue_job(
            "run_playground_memory_extraction",
            tool_id,
            thread_id,
            serialized,
            tool_map,
        )
        logger.info(
            "Enqueued playground memory extraction: tool=%s thread=%s",
            tool_id, thread_id,
        )
    except Exception as exc:
        logger.warning("Failed to enqueue playground memory extraction (non-fatal): %s", type(exc).__name__)


async def _log_playground_activity(
    *,
    thread_id: str,
    tool_name: str,
    llm_row: dict[str, Any] | None,
    last_llm_response: AIMessage | None,
    started_at: datetime,
) -> None:
    """Log an observability event for a playground session."""
    try:
        vendor_name = str((llm_row or {}).get("vendor_name", ""))
        model_name = str((llm_row or {}).get("name") or (llm_row or {}).get("model_name") or "")
        usage = await activity_manager.extract_usage_details(
            last_llm_response,
            configured_vendor_name=vendor_name,
            configured_model_name=model_name,
            fallback_vendor_name=detect_vendor(llm_row),
        )
        await activity_manager.log_event(
            thread_id=thread_id,
            source="playground",
            event_type="llm_response",
            actor_name="playground",
            node_name=f"playground-{tool_name}",
            node_type="playground",
            model_name=usage.get("model_name", model_name),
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
        logger.warning("Failed to log playground activity: %s", type(exc).__name__)
