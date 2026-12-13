"""Node tester: runs an individual agent node in isolation for testing."""

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph

from app.dal import node_dal
from app.utils.llm_compat import detect_vendor
from app.features.tracing.tracing_projects import get_testing_project_name, project_scope
from app.features.observability import activity_manager
from app.features.workflow.agent_text import NO_RESPONSE, written
from app.graph.nodes.agent_node import create_agent_node
from app.graph.state import WorkflowState
from app.utils.errors import NodeNotFoundError, WorkflowBuilderError, text_for_people
from app.utils.image_upload import extract_and_upload_images
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data)}\n\n"


def _build_human_message(
    message: str,
    attachments: list[dict[str, Any]] | None = None,
) -> HumanMessage:
    """Construct a plain or multimodal HumanMessage for the test run."""
    if not attachments:
        return HumanMessage(content=message)

    text_parts: list[str] = [message]
    image_blocks: list[dict[str, Any]] = []

    for att in attachments:
        file_type = att.get("file_type", "")
        name = att.get("original_name", "file")

        if file_type == "image":
            url = att.get("image_url") or att.get("file_url", "")
            if url:
                image_blocks.append({
                    "type": "image_url",
                    "image_url": {"url": url, "detail": "high"},
                })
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
                from app.utils.config import get_markitdown_shared_dir
                markitdown_dir = get_markitdown_shared_dir()
                text_parts.append(
                    f"\n[PDF document '{name}' uploaded for MarkItDown processing, "
                    f"shared_filename: {shared_fname}]\n"
                    f"Use the markitdown_convert_to_markdown tool with "
                    f'uri: "file:///{markitdown_dir.lstrip("/")}/{shared_fname}" '
                    f"to convert this PDF to Markdown. The full content will be "
                    f"returned in a single call."
                )
            elif doc_id:
                msg = (
                    f"\n[PDF document '{name}' uploaded — {total} pages, "
                    f"document_id: {doc_id}]\n"
                    f"Use the read_document_pages tool to read this document "
                    f"in chunks of 10 pages. Write key findings to the "
                    f"scratchpad as you go. Stop reading when you have enough "
                    f"information to answer the user's question."
                )
                if stor_path:
                    msg += (
                        f"\n[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
                text_parts.append(msg)
            else:
                extracted = att.get("extracted_text", "")
                if extracted:
                    text_parts.append(f"\n[PDF content – {name}]:\n{extracted}")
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
                from app.utils.config import get_markitdown_shared_dir
                markitdown_dir = get_markitdown_shared_dir()
                text_parts.append(
                    f"\n[Word document '{name}' uploaded for MarkItDown processing, "
                    f"shared_filename: {shared_fname}]\n"
                    f"Use the markitdown_convert_to_markdown tool with "
                    f'uri: "file:///{markitdown_dir.lstrip("/")}/{shared_fname}" '
                    f"to convert this document to Markdown. The full content will be "
                    f"returned in a single call."
                )
            elif doc_id:
                msg = (
                    f"\n[Word document '{name}' uploaded — {total} pages, "
                    f"document_id: {doc_id}]\n"
                    f"Use the read_document_pages tool to read this document "
                    f"in chunks of 10 pages. Write key findings to the "
                    f"scratchpad as you go. Stop reading when you have enough "
                    f"information to answer the user's question."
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
        return HumanMessage(content=combined_text, additional_kwargs=written(message, attachments))

    content: list[dict[str, Any]] = [{"type": "text", "text": combined_text}]
    content.extend(image_blocks)
    return HumanMessage(content=content, additional_kwargs=written(message, attachments))


def _build_initial_state(
    message: str,
    attachments: list[dict[str, Any]] | None = None,
    *,
    max_iterations: int = 10,
) -> dict[str, Any]:
    """Build a minimal WorkflowState dict for the single-node test graph."""
    human_msg = _build_human_message(message, attachments)
    return {
        "messages": [human_msg],
        "query_parts": {},
        "max_iterations": max_iterations,
        "invocations": {},
        "actions": [],
        "current_turn": 0,
        "next_nodes": [],
    }


async def run_agent_node_test_stream(
    node_id: str,
    message: str,
    attachments: list[dict[str, Any]] | None = None,
) -> AsyncIterator[str]:
    """Run a saved agent node in isolation and stream the response via SSE.

    Creates a throwaway single-node StateGraph (START -> agent -> END),
    compiles it without checkpointing, and uses ``astream_events`` for
    token-level streaming.
    """
    node_row = await node_dal.get_node(node_id)
    if not node_row:
        raise NodeNotFoundError(node_id)

    if node_row.get("node_type") != "agent":
        raise WorkflowBuilderError(
            f"Only agent nodes can be tested. Got '{node_row.get('node_type')}'",
            status_code=400,
        )

    config = node_row.get("config", {}) or {}
    config["node_name"] = node_row.get("name", "test_agent")
    max_iterations: int = config.get("max_iterations", 10)

    from app.features.channels.file_processor import needs_processing, process_raw_attachment
    if attachments and any(needs_processing(a) for a in attachments):
        from app.features.workflow.pdf_policy import normalize_pdf_ocr_mode, resolve_llm_for_ocr
        ocr_mode = normalize_pdf_ocr_mode(config.get("pdf_ocr_mode"))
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

    try:
        agent_callable = await create_agent_node(config)
    except Exception as exc:
        logger.error("Failed to build agent callable for test: %s", type(exc).__name__)
        raise WorkflowBuilderError(
            f"The agent could not be started. {text_for_people(exc)}", status_code=400,
        )

    graph = StateGraph(WorkflowState)
    graph.add_node("agent", agent_callable)
    graph.add_edge(START, "agent")
    graph.add_edge("agent", END)
    compiled = graph.compile()

    testing_project = get_testing_project_name()
    thread_id = f"test-{node_id}-{uuid.uuid4().hex[:8]}"
    run_config: dict[str, Any] = {
        "recursion_limit": max_iterations + 5, "configurable": {"thread_id": thread_id},
    }

    initial_state = _build_initial_state(message, attachments, max_iterations=max_iterations)
    full_response_parts: list[str] = []
    node_name = node_row.get("name", "test_agent")
    started_at = datetime.now(UTC)
    last_llm_output: AIMessage | None = None
    node_output_messages: list[Any] | None = None

    try:
        with project_scope(testing_project):
            async for event in compiled.astream_events(
                initial_state,
                config=run_config,
                version="v2",
            ):
                kind = event.get("event", "")

                if kind == "on_chat_model_end":
                    output = event.get("data", {}).get("output")
                    if isinstance(output, AIMessage):
                        last_llm_output = output
                        has_tools = bool(getattr(output, "tool_calls", None))
                        text = extract_text_content(output.content)
                        if text:
                            if has_tools:
                                yield _sse_event({"type": "thinking", "content": text})
                            else:
                                full_response_parts.append(text)
                                yield _sse_event({"type": "chunk", "content": text})

                elif kind == "on_chain_end" and event.get("name") == "agent":
                    output = event.get("data", {}).get("output", {})
                    if isinstance(output, dict) and output.get("messages"):
                        node_output_messages = output["messages"]

                elif kind == "on_tool_start":
                    tool_name = event.get("name", "")
                    if tool_name:
                        yield _sse_event({"type": "tool_call", "name": tool_name})

                elif kind == "on_tool_end":
                    tool_name = event.get("name", "")
                    if tool_name:
                        yield _sse_event({"type": "tool_result", "name": tool_name})

        if last_llm_output:
            last_llm_output = await extract_and_upload_images(last_llm_output)

        final_text = ""
        if last_llm_output and getattr(last_llm_output, "content", None):
            final_text = extract_text_content(last_llm_output.content)
        if not final_text:
            final_text = "".join(full_response_parts)

        if not final_text and node_output_messages:
            for msg in reversed(node_output_messages):
                if isinstance(msg, AIMessage):
                    text = extract_text_content(msg.content)
                    if text.strip():
                        final_text = text.strip()
                        yield _sse_event({"type": "chunk", "content": final_text})
                        break

        final_text = final_text or NO_RESPONSE
        yield _sse_event({"type": "done", "response": final_text})

        await _log_node_test_activity(
            thread_id=thread_id,
            node_name=node_name,
            config=config,
            last_llm_output=last_llm_output,
            started_at=started_at,
        )

    except asyncio.CancelledError:
        logger.info("Node test stream cancelled (client disconnected): node_id=%s", node_id)
        yield _sse_event({"type": "terminated", "message": "Client disconnected"})
        return
    except Exception as exc:
        logger.error("Agent test execution failed: %s", type(exc).__name__)
        yield _sse_event({"type": "error", "message": text_for_people(exc)})


async def _log_node_test_activity(
    *,
    thread_id: str,
    node_name: str,
    config: dict[str, Any],
    last_llm_output: AIMessage | None,
    started_at: datetime,
) -> None:
    """Log an observability event for an agent node test run."""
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
            source="node_testing",
            event_type="llm_response",
            actor_name=node_name,
            node_name=node_name,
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
        logger.warning("Failed to log node test activity: %s", exc)
