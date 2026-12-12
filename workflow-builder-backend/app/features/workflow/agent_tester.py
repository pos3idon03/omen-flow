"""Standalone agent tester: runs an agent from the standalone_agents table with persistent chat history.

Supports tool guards (approval before execution) via a lightweight guard-checker
node and LangGraph checkpointing.  The graph is: START → agent → guard_checker,
with a conditional edge from guard_checker back to agent (on approval) or to END.
"""

import asyncio
import json
import uuid
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph

from app.dal import agent_dal, agent_chat_dal
from app.utils.llm_compat import detect_vendor
from app.features.tracing.tracing_projects import (
    get_agent_testing_project_name,
    project_scope,
)
from app.features.observability import activity_manager
from app.features.workflow import pause_gate, thread_lock
from app.features.workflow.checkpoint_pool import get_async_postgres_saver
from app.features.workflow.workflow_executor import (
    _iter_with_heartbeat,
    _KEEPALIVE_SENTINEL,
    _check_interrupt,
    _is_expected_interrupt_error,
    _refusals_as_events,
)
from app.features.workflow.memory_retriever import retrieve_relevant_memories
from app.features.workflow.soul_rag import retrieve_soul_context
from app.graph.nodes.agent_node import create_agent_node
from app.graph.state import WorkflowState
from app.utils.errors import WorkflowBuilderError
from app.utils.image_upload import extract_and_upload_images
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename
from app.utils.url_validator import is_safe_url

logger = get_logger(__name__)


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


# ---------------------------------------------------------------------------
# Guard checker node & routing
# ---------------------------------------------------------------------------


def _guard_checker(state: WorkflowState) -> dict[str, Any]:
    """Lightweight guard handler for standalone agent graphs.

    Mirrors the supervisor's ``handle_pending_guard`` logic: reads
    ``pending_guard_approval``, calls ``interrupt()`` for unapproved
    guards, and processes the human decision on resume.
    """
    from langgraph.types import interrupt

    pending = state.get("pending_guard_approval", [])
    handled_ids = set(state.get("handled_guard_ids", []))
    approved_names = set(state.get("approved_guard_tools", []))
    unapproved = [
        g for g in pending
        if g.get("guard_id") not in handled_ids
        and g.get("tool_name") not in approved_names
    ]

    if not unapproved:
        return {"next_nodes": []}

    guard = unapproved[0]
    tool_name = guard.get("tool_name", "unknown")

    logger.info(
        "Guard checker handling approval for tool '%s' (agent '%s')",
        tool_name,
        guard.get("node"),
    )

    approval = interrupt(guard)
    approval_str = str(approval).strip().lower()

    guard_id = guard.get("guard_id", "")

    if approval_str in ("approved", "yes", "true", "approve"):
        logger.info("Guard approved for tool '%s'", tool_name)
        return {
            "approved_guard_tools": [tool_name],
            "handled_guard_ids": [guard_id] if guard_id else [],
            "next_nodes": ["agent"],
            "actions": [f"guard_checker:guard_approved:{tool_name}"],
            "messages": [
                HumanMessage(
                    content=(
                        f"[Approval Granted] The action '{tool_name}' has been approved. "
                        f"Please proceed and execute the '{tool_name}' tool call again "
                        f"with the same arguments as before."
                    )
                )
            ],
        }

    feedback_text = ""
    raw = str(approval)
    if ":" in raw:
        feedback_text = raw.split(":", 1)[1].strip()

    base_result: dict[str, Any] = {
        "next_nodes": [],
        "handled_guard_ids": [guard_id] if guard_id else [],
    }

    if feedback_text:
        logger.info(
            "Guard rejected with feedback for tool '%s': %s",
            tool_name, feedback_text[:120],
        )
        return {
            **base_result,
            "actions": [f"guard_checker:guard_rejected_with_feedback:{tool_name}"],
            "messages": [
                AIMessage(
                    content=(
                        f"The action '{tool_name}' was not approved by the reviewer. "
                        f"Reviewer feedback: {feedback_text}"
                    ),
                ),
            ],
        }

    logger.info("Guard rejected for tool '%s': %s", tool_name, approval_str)
    return {
        **base_result,
        "actions": [f"guard_checker:guard_rejected:{tool_name}"],
        "messages": [
            AIMessage(
                content=f"The action '{tool_name}' was not approved by the reviewer.",
            )
        ],
    }


def _route_after_guard(state: WorkflowState) -> str:
    """Route back to agent if a guard was just approved, otherwise end."""
    next_nodes = state.get("next_nodes", [])
    if "agent" in next_nodes:
        return "agent"
    return END


# ---------------------------------------------------------------------------
# Graph compilation helpers
# ---------------------------------------------------------------------------


async def _compile_agent_graph(agent_callable: Any) -> Any:
    """Build and compile the agent graph with guard support and checkpointer."""
    checkpointer = await get_async_postgres_saver()

    graph = StateGraph(WorkflowState)
    graph.add_node("agent", agent_callable)
    graph.add_node("guard_checker", _guard_checker)
    graph.add_edge(START, "agent")
    graph.add_edge("agent", "guard_checker")
    graph.add_conditional_edges("guard_checker", _route_after_guard)

    compiled = graph.compile(checkpointer=checkpointer)
    if not checkpointer:
        logger.warning(
            "Agent graph compiled without checkpointer. Tool guards require "
            "CHECKPOINT_DB_URI to be set for interrupt/resume support."
        )
    return compiled


def _build_agent_run_config(thread_id: str, max_iterations: int) -> dict[str, Any]:
    """Build the LangGraph run config with thread-scoped checkpointing."""
    return {
        "recursion_limit": max(max_iterations * 4, 20),
        "configurable": {"thread_id": thread_id, **pause_gate.STRICT_RESUME},
    }


# ---------------------------------------------------------------------------
# Message helpers
# ---------------------------------------------------------------------------


def _build_human_message(
    message: str,
    attachments: list[dict[str, Any]] | None = None,
) -> HumanMessage:
    """Construct a plain or multimodal HumanMessage.

    PDFs with a ``document_id`` are not inlined; the agent reads them
    iteratively via auto-injected tools.
    """
    if not attachments:
        return HumanMessage(content=message)

    text_parts: list[str] = [message]
    image_blocks: list[dict[str, Any]] = []

    for att in attachments:
        file_type = att.get("file_type", "")
        name = att.get("original_name", "file")

        if file_type == "image":
            url = att.get("image_url") or att.get("file_url", "")
            if url and is_safe_url(url):
                image_blocks.append({
                    "type": "image_url",
                    "image_url": {"url": url, "detail": "high"},
                })
            elif url:
                logger.warning(
                    "Blocked unsafe image URL in attachment: %s", url[:200],
                )
            ocr_text = att.get("extracted_text", "")
            if ocr_text:
                text_parts.append(f"\n[OCR text extracted from {name}]:\n{ocr_text}")
        elif file_type == "voice":
            transcript = att.get("extracted_text", "")
            if transcript:
                text_parts.append(f"\n[Voice message transcription from {name}]:\n{transcript}")
        elif file_type == "excel":
            content = att.get("extracted_text", "")
            if content:
                text_parts.append(f"\n[Excel file content – {name}]:\n{content}")
            text_parts.append(
                f"\nThe Excel file '{name}' is available for detailed analysis "
                f"using the excel_* tools. Note: Some cells may contain formulas. "
                f"If you need to edit this file, first call excel_inspect_workbook "
                f"to see the full formula map before making changes."
            )
        elif file_type == "powerpoint":
            extracted = att.get("extracted_text", "")
            if extracted:
                text_parts.append(f"\n[PowerPoint content – {name}]:\n{extracted}")
        elif file_type == "pdf":
            shared_fname = att.get("shared_filename")
            doc_id = att.get("document_id")
            total = att.get("total_pages", 0)
            stor_path = att.get("storage_path", "")
            mime = att.get("mime_type", "application/pdf")
            if shared_fname:
                shared_fname = sanitize_filename(shared_fname)
                from app.utils.config import get_markitdown_shared_dir
                markitdown_dir = get_markitdown_shared_dir()
                text_parts.append(
                    f"\n[PDF document '{name}' uploaded for MarkItDown processing, "
                    f"shared_filename: {shared_fname}, "
                    f'uri: "file:///{markitdown_dir.lstrip("/")}/{shared_fname}"]'
                )
            elif doc_id:
                msg = (
                    f"\n[PDF document '{name}' uploaded — {total} pages, "
                    f"document_id: {doc_id}]"
                )
                if stor_path:
                    msg += (
                        f"\n[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
                text_parts.append(msg)
            else:
                pdf_text = att.get("extracted_text", "")
                if pdf_text:
                    text_parts.append(f"\n[PDF content – {name}]:\n{pdf_text}")
                if stor_path:
                    text_parts.append(
                        f"[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
        elif file_type == "document":
            shared_fname = att.get("shared_filename")
            doc_id = att.get("document_id")
            total = att.get("total_pages", 0)
            stor_path = att.get("storage_path", "")
            mime = att.get("mime_type", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            if shared_fname:
                shared_fname = sanitize_filename(shared_fname)
                from app.utils.config import get_markitdown_shared_dir
                markitdown_dir = get_markitdown_shared_dir()
                text_parts.append(
                    f"\n[Word document '{name}' uploaded for MarkItDown processing, "
                    f"shared_filename: {shared_fname}, "
                    f'uri: "file:///{markitdown_dir.lstrip("/")}/{shared_fname}"]'
                )
            elif doc_id:
                msg = (
                    f"\n[Word document '{name}' uploaded — {total} pages, "
                    f"document_id: {doc_id}]"
                )
                if stor_path:
                    msg += (
                        f"\n[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
                text_parts.append(msg)
            else:
                doc_text = att.get("extracted_text", "")
                if doc_text:
                    text_parts.append(f"\n[Word document content – {name}]:\n{doc_text}")
                if stor_path:
                    text_parts.append(
                        f"[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )

    combined_text = "\n".join(text_parts)

    if not image_blocks:
        return HumanMessage(content=combined_text)

    content: list[dict[str, Any]] = [{"type": "text", "text": combined_text}]
    content.extend(image_blocks)
    return HumanMessage(content=content)


async def _load_chat_history(
    agent_id: str,
    thread_id: str,
) -> list[HumanMessage | AIMessage]:
    """Load previous messages from persistent storage into LangChain message objects."""
    rows = await agent_chat_dal.get_thread_messages(agent_id, thread_id)
    messages: list[HumanMessage | AIMessage] = []
    for row in rows:
        if row["role"] == "user":
            messages.append(HumanMessage(content=row["content"]))
        else:
            messages.append(AIMessage(content=row["content"]))
    return messages


def _build_initial_state(
    history: list[HumanMessage | AIMessage],
    message: str,
    attachments: list[dict[str, Any]] | None = None,
    *,
    max_iterations: int = 10,
    requester_user_id: str | None = None,
    memory_context: str = "",
    soul_summary: str = "",
) -> dict[str, Any]:
    """Build a WorkflowState dict including chat history plus the new user message."""
    human_msg = _build_human_message(message, attachments)
    return {
        "messages": [*history, human_msg],
        "query_parts": {},
        "max_iterations": max_iterations,
        "invocations": {},
        "actions": [],
        "current_turn": 0,
        "next_nodes": [],
        "pending_guard_approval": [],
        "approved_guard_tools": [],
        "handled_guard_ids": [],
        "requester_user_id": requester_user_id or "",
        "memory_context": memory_context,
        "soul_summary": soul_summary,
    }


def _extract_node_response(event: dict[str, Any]) -> str | None:
    """Extract the final AI text from an ``on_chain_end`` event for the agent node.

    When the agent uses execution modes that run a nested graph internally
    (e.g. deep_agent), the inner LLM calls may not produce ``on_chat_model_end``
    events visible to the outer ``astream_events`` stream.  The node's output
    ``messages`` list always contains the authoritative result, so we extract
    the last non-empty AI message from there as a fallback.
    """
    output = event.get("data", {}).get("output", {})
    if not isinstance(output, dict):
        return None
    msgs = output.get("messages")
    if not msgs:
        return None
    for msg in reversed(msgs):
        if isinstance(msg, AIMessage):
            text = extract_text_content(msg.content)
            if text.strip():
                return text.strip()
    return None


# ---------------------------------------------------------------------------
# State-based response extraction (fallback for nested execution modes)
# ---------------------------------------------------------------------------


async def _extract_response_from_state(
    compiled: Any,
    run_config: dict[str, Any],
) -> str:
    """Retrieve the final AI response directly from the graph state.

    Execution modes like ``deep_agent`` run a nested compiled graph via
    ``ainvoke``, so their inner LLM calls don't emit ``on_chat_model_end``
    events visible to the outer ``astream_events`` stream.  When the
    streaming layer fails to capture any output, this function reads the
    persisted graph state and extracts the last AI message as a reliable
    fallback.
    """
    try:
        state = await compiled.aget_state(run_config)
        values = state.values if state else None
        messages = (values or {}).get("messages", [])
        for msg in reversed(messages):
            if isinstance(msg, AIMessage):
                raw = msg.content
                logger.info(
                    "State fallback: AIMessage content_type=%s, repr=%.300s",
                    type(raw).__name__,
                    repr(raw)[:300],
                )
                text = extract_text_content(raw)
                if text.strip():
                    logger.info(
                        "Recovered agent response from graph state (%d chars)",
                        len(text),
                    )
                    return text.strip()
        logger.warning("State fallback: no non-empty AIMessage found in %d messages", len(messages))
    except Exception as exc:
        logger.warning("Failed to extract response from graph state: %s", exc)
    return ""


# ---------------------------------------------------------------------------
# Shared streaming logic
# ---------------------------------------------------------------------------


async def _stream_graph_events(
    compiled: Any,
    query: Any,
    run_config: dict[str, Any],
    project_name: str,
    *,
    agent_id: str,
    agent_name: str,
    thread_id: str,
    config: dict[str, Any],
    source_override: str | None = None,
    workflow_name_override: str | None = None,
) -> AsyncIterator[str]:
    """Run the compiled graph and yield SSE events.

    Handles LLM streaming, tool calls, guard interrupts, error recovery,
    and message persistence.  Used by both initial-run and resume paths.

    Deduplication: tracks already-emitted text hashes so the same content
    is never sent as both ``thinking`` and ``chunk``.
    """
    held = thread_lock.current(thread_id)
    full_response_parts: list[str] = []
    tool_names: list[str] = []
    started_at = datetime.now(UTC)
    last_llm_output: AIMessage | None = None
    last_text_only_output: AIMessage | None = None
    node_response: str | None = None
    _emitted_hashes: set[int] = set()

    def _dedup_text(text: str) -> bool:
        """Return True if this text was already emitted (skip it)."""
        h = hash(text.strip()[:500])
        if h in _emitted_hashes:
            return True
        _emitted_hashes.add(h)
        return False

    try:
        with project_scope(project_name):
            async for event in _iter_with_heartbeat(
                held.steps(compiled.astream_events(query, config=run_config, version="v2")),
            ):
                if event is _KEEPALIVE_SENTINEL:
                    yield ": keepalive\n\n"
                    continue

                kind = event.get("event", "")

                if kind == "on_chat_model_end":
                    output = event.get("data", {}).get("output")
                    if isinstance(output, AIMessage):
                        last_llm_output = output
                        has_tools = bool(getattr(output, "tool_calls", None))
                        text = extract_text_content(output.content)
                        if not text:
                            logger.info(
                                "on_chat_model_end: empty text from content_type=%s, repr=%.300s",
                                type(output.content).__name__,
                                repr(output.content)[:300],
                            )
                        if text and not _dedup_text(text):
                            if has_tools:
                                yield _sse_event({"type": "thinking", "content": text})
                            else:
                                last_text_only_output = output
                                full_response_parts.append(text)
                                yield _sse_event({"type": "chunk", "content": text})

                elif kind == "on_chain_end":
                    chain_name = event.get("name", "")
                    if chain_name == "agent":
                        node_response = _extract_node_response(event)
                        logger.info(
                            "on_chain_end[agent]: node_response=%s, output_keys=%s",
                            "set" if node_response else "None",
                            list((event.get("data", {}).get("output") or {}).keys())
                            if isinstance(event.get("data", {}).get("output"), dict) else "non-dict",
                        )

                elif kind == "on_chain_end" and event.get("name") == "guard_checker":
                    output = event.get("data", {}).get("output", {})
                    if isinstance(output, dict):
                        for msg in output.get("messages", []):
                            if isinstance(msg, AIMessage) and msg.content:
                                text = extract_text_content(msg.content)
                                if text and not _dedup_text(text):
                                    full_response_parts.append(text)
                                    yield _sse_event({"type": "chunk", "content": text})

                elif kind == "on_tool_start":
                    tool_name = event.get("name", "")
                    if tool_name:
                        tool_names.append(tool_name)
                        yield _sse_event({"type": "tool_call", "name": tool_name})

                elif kind == "on_tool_end":
                    tool_name = event.get("name", "")
                    if tool_name:
                        yield _sse_event({"type": "tool_result", "name": tool_name})

    except asyncio.CancelledError:
        logger.info("Agent stream cancelled: agent_id=%s", agent_id)
        yield _sse_event({"type": "terminated", "message": "Client disconnected"})
        raise  # or a plan would go on with its next step
    except Exception as exc:
        if _is_expected_interrupt_error(exc):
            logger.info("Agent graph interrupted (guard pending): agent_id=%s", agent_id)
        else:
            logger.error("Standalone agent execution failed: %s", exc, exc_info=True)
            yield _sse_event({"type": "error", "message": str(exc)})
            return

    interrupt_data = None
    if getattr(compiled, "checkpointer", None) is not None:
        interrupt_data = await _check_interrupt(compiled, run_config)

    if interrupt_data:
        await held.release()
        yield _sse_event({
            "type": "guard_pending",
            "thread_id": thread_id,
            **interrupt_data,
        })
        return

    authoritative_output = last_text_only_output or last_llm_output
    if authoritative_output:
        authoritative_output = await extract_and_upload_images(authoritative_output)

    final_text = ""

    joined_parts = "".join(full_response_parts)
    if joined_parts:
        final_text = joined_parts
    elif authoritative_output and getattr(authoritative_output, "content", None):
        final_text = extract_text_content(authoritative_output.content)

    if not final_text and node_response:
        if not _dedup_text(node_response):
            final_text = node_response

    logger.info(
        "Stream result: last_llm_output=%s, parts=%d, node_response=%s, final_text_len=%d",
        type(last_llm_output).__name__ if last_llm_output else "None",
        len(full_response_parts),
        "set" if node_response else "None",
        len(final_text),
    )

    if not final_text:
        final_text = await _extract_response_from_state(compiled, run_config)

    final_text = final_text or "No response generated"
    await held.release()
    yield _sse_event({"type": "done", "response": final_text})

    try:
        await agent_chat_dal.save_message(
            agent_id=agent_id,
            thread_id=thread_id,
            role="assistant",
            content=final_text,
            tool_calls=tool_names,
        )
    except Exception as exc:
        logger.warning("Failed to persist assistant message for agent '%s': %s", agent_id, exc)

    try:
        await _log_agent_test_activity(
            thread_id=thread_id,
            agent_name=agent_name,
            config=config,
            last_llm_output=last_llm_output,
            started_at=started_at,
            source_override=source_override,
            workflow_name_override=workflow_name_override,
        )
    except Exception as exc:
        logger.warning("Failed to log agent test activity: %s", exc)


# ---------------------------------------------------------------------------
# Memory helpers
# ---------------------------------------------------------------------------


def _extract_skill_ids_from_config(config: dict[str, Any]) -> list[str]:
    """Extract skill/tool UUIDs from an agent config, mirroring
    ``_extract_tool_map_from_manifest`` for workflows.

    The ``skills`` list may contain either config dicts (``{"id": "...", "name": "..."}``)
    or plain string IDs; both forms are accepted.
    """
    ids: list[str] = []
    for skill in config.get("skills", []):
        if isinstance(skill, dict):
            tid = str(skill.get("id", "")).strip()
        else:
            tid = str(skill).strip()
        if tid:
            ids.append(tid)
    return ids


async def _retrieve_agent_memories_safe(
    agent_id: str,
    message: str,
    tool_ids: list[str] | None = None,
) -> str:
    """Retrieve cross-run memories for a standalone agent, swallowing errors."""
    try:
        return await retrieve_relevant_memories(
            workflow_id=agent_id,
            org_id="default",
            user_message=message,
            tool_ids=tool_ids or [],
        )
    except Exception as exc:
        logger.warning("Agent memory retrieval failed (non-fatal): %s", exc)
        return ""


def _agent_config_to_manifest(agent_row: dict[str, Any]) -> dict[str, Any]:
    """Build a lightweight manifest dict from a standalone agent row for SOUL intent mapping."""
    config = agent_row.get("config", {}) or {}
    prompt = config.get("prompt", {}) or {}
    return {
        "name": agent_row.get("name", ""),
        "description": agent_row.get("description", ""),
        "nodes": [
            {
                "id": "agent",
                "node_type": "agent",
                "name": agent_row.get("name", ""),
                "description": agent_row.get("description", ""),
                "config": {"prompt": prompt},
            },
        ],
        "edges": [],
    }


async def _retrieve_soul_context_safe(agent_row: dict[str, Any]) -> str:
    """Retrieve SOUL context for a standalone agent, swallowing errors."""
    try:
        manifest = _agent_config_to_manifest(agent_row)
        result = await retrieve_soul_context(manifest)
        return result.get("soul_summary", "")
    except Exception as exc:
        logger.warning("Agent SOUL retrieval failed (non-fatal): %s", exc)
        return ""


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


async def run_standalone_agent_stream(
    agent_id: str,
    message: str,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    project_name_override: str | None = None,
    timeout_seconds: int | None = None,
    source_override: str | None = None,
    workflow_name_override: str | None = None,
) -> AsyncIterator[str]:
    """Run a standalone agent with persistent chat and stream the response via SSE.

    Reuses ``create_agent_node`` for identical behaviour to workflow execution.
    Each standalone agent traces to its own Phoenix project ``ag-{name}-{id8}``
    unless ``project_name_override`` is given (used by the deep-agent orchestrator
    to group all traces under a single chain).

    When *timeout_seconds* is set, the whole graph execution is capped at that
    duration.  If it fires, a ``terminated`` event is emitted with whatever
    partial output was captured.

    When *source_override* / *workflow_name_override* are set, observability
    events are logged under that source and workflow name instead of the
    default ``agent_testing``.
    """
    agent_row = await agent_dal.get_agent(agent_id)
    if not agent_row:
        raise WorkflowBuilderError(f"Standalone agent '{agent_id}' not found", status_code=404)
    thread_id = thread_id or f"ag-{agent_id[:8]}-{uuid.uuid4().hex[:8]}"

    async def events() -> AsyncIterator[str]:
        await pause_gate.ensure_typed_allowed(thread_id)
        async with thread_lock.hold(thread_id):
            async with aclosing(_run_agent_stream(
                agent_row, agent_id, message, thread_id, attachments, requester_user_id,
                project_name_override, timeout_seconds, source_override, workflow_name_override,
            )) as run:
                async for event in run:
                    yield event

    async with aclosing(_refusals_as_events(events())) as stream:
        async for event in stream:
            yield event


async def _run_agent_stream(
    agent_row: dict[str, Any],
    agent_id: str,
    message: str,
    thread_id: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    project_name_override: str | None,
    timeout_seconds: int | None,
    source_override: str | None,
    workflow_name_override: str | None,
) -> AsyncIterator[str]:
    from app.features.channels.file_processor import needs_processing, process_raw_attachment
    if attachments and any(needs_processing(a) for a in attachments):
        agent_config = agent_row.get("config", {}) or {}
        from app.features.workflow.pdf_policy import normalize_pdf_ocr_mode, resolve_llm_for_ocr
        ocr_mode = normalize_pdf_ocr_mode(agent_config.get("pdf_ocr_mode"))
        llm_kw: dict[str, Any] = {}
        if ocr_mode == "llm_ocr":
            try:
                resolved = await resolve_llm_for_ocr()
                if resolved:
                    llm_kw.update(llm_model=resolved.model, llm_api_key=resolved.api_key,
                                  llm_model_type=resolved.model_type, llm_api_base=resolved.api_base)
                else:
                    ocr_mode = "pymupdf"
            except Exception:
                ocr_mode = "pymupdf"
        enriched: list[dict[str, Any]] = []
        for att in attachments:
            if needs_processing(att):
                att = await process_raw_attachment(att, pdf_ocr_mode=ocr_mode, **llm_kw)
            enriched.append(att)
        attachments = enriched

    yield _sse_event({"type": "thread_id", "thread_id": thread_id})

    config = agent_row.get("config", {}) or {}
    agent_name = agent_row.get("name", "standalone_agent")
    config["node_name"] = agent_name
    max_iterations: int = config.get("max_iterations", 10)

    try:
        agent_callable = await create_agent_node(config)
    except Exception as exc:
        logger.error("Failed to build standalone agent callable: %s", exc, exc_info=True)
        raise WorkflowBuilderError(f"Failed to initialise agent: {exc}", status_code=400)

    compiled = await _compile_agent_graph(agent_callable)
    has_checkpointer = getattr(compiled, "checkpointer", None) is not None

    project_name = project_name_override or get_agent_testing_project_name(agent_name, agent_id)
    run_config = _build_agent_run_config(thread_id, max_iterations)

    # Determine the graph input:
    # - Pending question → the user message answers it
    # - Checkpointer available → only new message (checkpoint has history)
    # - No checkpointer → full history from DB (guards won't pause)
    answer = await pause_gate.typed_answer(compiled, run_config, message)
    if answer is not None:
        query: Any = answer.query
        if answer.note:
            yield _sse_event({"type": "chunk", "content": answer.note})
    elif has_checkpointer:
        skill_ids = _extract_skill_ids_from_config(config)
        memory_context, soul_summary = await asyncio.gather(
            _retrieve_agent_memories_safe(agent_id, message, tool_ids=skill_ids),
            _retrieve_soul_context_safe(agent_row),
        )
        query = _build_initial_state(
            [],
            message,
            attachments,
            max_iterations=max_iterations,
            requester_user_id=requester_user_id,
            memory_context=memory_context,
            soul_summary=soul_summary,
        )
    else:
        history = await _load_chat_history(agent_id, thread_id)
        skill_ids = _extract_skill_ids_from_config(config)
        memory_context, soul_summary = await asyncio.gather(
            _retrieve_agent_memories_safe(agent_id, message, tool_ids=skill_ids),
            _retrieve_soul_context_safe(agent_row),
        )
        query = _build_initial_state(
            history,
            message,
            attachments,
            max_iterations=max_iterations,
            requester_user_id=requester_user_id,
            memory_context=memory_context,
            soul_summary=soul_summary,
        )

    await agent_chat_dal.save_message(
        agent_id=agent_id,
        thread_id=thread_id,
        role="user",
        content=message,
        attachments=[a for a in (attachments or [])],
    )

    stream = _stream_graph_events(
        compiled,
        query,
        run_config,
        project_name,
        agent_id=agent_id,
        agent_name=agent_name,
        thread_id=thread_id,
        config=config,
        source_override=source_override,
        workflow_name_override=workflow_name_override,
    )

    if timeout_seconds is not None and timeout_seconds > 0:
        deadline = asyncio.get_event_loop().time() + timeout_seconds
        try:
            async for chunk in stream:
                yield chunk
                remaining = deadline - asyncio.get_event_loop().time()
                if remaining <= 0:
                    raise asyncio.TimeoutError()
        except asyncio.TimeoutError:
            logger.warning(
                "run_standalone_agent_stream timed out after %ds: agent=%s",
                timeout_seconds, agent_id,
            )
            yield _sse_event({
                "type": "terminated",
                "message": f"Execution timed out after {timeout_seconds}s",
            })
    else:
        async for chunk in stream:
            yield chunk


async def resume_standalone_agent_stream(
    agent_id: str,
    thread_id: str,
    decision: str,
    feedback: str | None = None,
) -> AsyncIterator[str]:
    """Resume a standalone agent after a guard interrupt.

    Rebuilds the same graph, loads the checkpoint for *thread_id*, and
    resumes with the human's approval/rejection decision.
    """
    agent_row = await agent_dal.get_agent(agent_id)
    if not agent_row:
        raise WorkflowBuilderError(
            f"Standalone agent '{agent_id}' not found", status_code=404,
        )

    async def events() -> AsyncIterator[str]:
        await pause_gate.ensure_typed_allowed(thread_id)
        async with thread_lock.hold(thread_id):
            async with aclosing(
                _resume_agent_stream(agent_row, agent_id, thread_id, decision, feedback),
            ) as run:
                async for event in run:
                    yield event

    async with aclosing(_refusals_as_events(events())) as stream:
        async for event in stream:
            yield event


async def _resume_agent_stream(
    agent_row: dict[str, Any],
    agent_id: str,
    thread_id: str,
    decision: str,
    feedback: str | None,
) -> AsyncIterator[str]:
    config = agent_row.get("config", {}) or {}
    agent_name = agent_row.get("name", "standalone_agent")
    config["node_name"] = agent_name
    max_iterations: int = config.get("max_iterations", 10)

    try:
        agent_callable = await create_agent_node(config)
    except Exception as exc:
        logger.error("Failed to build agent callable for resume: %s", exc, exc_info=True)
        raise WorkflowBuilderError(f"Failed to initialise agent: {exc}", status_code=400)

    compiled = await _compile_agent_graph(agent_callable)
    if not getattr(compiled, "checkpointer", None):
        raise WorkflowBuilderError(
            "Cannot resume agent: no checkpointer configured (set CHECKPOINT_DB_URI).",
            status_code=503,
        )

    project_name = get_agent_testing_project_name(agent_name, agent_id)
    run_config = _build_agent_run_config(thread_id, max_iterations)

    if decision == "approved":
        human_input = "approved"
    elif feedback:
        human_input = f"rejected: {feedback}"
    else:
        human_input = "rejected"

    answer = await pause_gate.typed_resume(compiled, run_config, human_input)
    if answer.note:
        yield _sse_event({"type": "chunk", "content": answer.note})

    async for chunk in _stream_graph_events(
        compiled,
        answer.query,
        run_config,
        project_name,
        agent_id=agent_id,
        agent_name=agent_name,
        thread_id=thread_id,
        config=config,
    ):
        yield chunk


# ---------------------------------------------------------------------------
# Observability
# ---------------------------------------------------------------------------


async def _log_agent_test_activity(
    *,
    thread_id: str,
    agent_name: str,
    config: dict[str, Any],
    last_llm_output: AIMessage | None,
    started_at: datetime,
    source_override: str | None = None,
    workflow_name_override: str | None = None,
) -> None:
    """Log an observability event for a standalone agent test run.

    When *source_override* / *workflow_name_override* are provided the event
    is attributed to that source and virtual workflow (e.g. Deep Agent or
    Free Planning) instead of the default ``agent_testing``.
    """
    try:
        llm_cfg = config.get("llm_config") or {}
        vendor_name = str(llm_cfg.get("vendor_name", ""))
        model_name = str(llm_cfg.get("name") or llm_cfg.get("model_name") or "")
        usage = await activity_manager.extract_usage_details(
            last_llm_output,
            configured_vendor_name=vendor_name,
            configured_model_name=model_name,
            fallback_vendor_name=detect_vendor(llm_cfg),
        )
        await activity_manager.log_event(
            thread_id=thread_id,
            source=source_override or "agent_testing",
            workflow_name=workflow_name_override or "",
            event_type="llm_response",
            actor_name=agent_name,
            node_name=agent_name,
            node_type="agent",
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
        logger.warning("Failed to log standalone agent test activity: %s", exc)
