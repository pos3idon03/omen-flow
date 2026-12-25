"""SSE streaming for the LLM Compare feature.

Accepts a single LLM config ID + user message, initialises the chat model,
and streams the response token-by-token as SSE events.  Supports optional
prompt library resolution, multimodal attachments, and a ReAct tool-calling
loop.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, AsyncIterator, Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.dal import llm_dal, prompt_dal
from app.features.approvals.without_reviewer import why_not_run
from app.features.claims.corrections import made_whole
from app.features.tools.connected_apps.catalogue import is_connected_app
from app.features.tracing.tracing_projects import private_scope
from app.features.workflow.human_message import image_block
from app.features.llm_vendor.model_info import media_kind
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.models.prompt import Prompt
from app.utils.errors import LLMConfigNotFoundError, WorkflowBuilderError
from app.utils.llm_compat import adapter_for, has_tool_calls as _has_tool_calls
from app.utils.logger import get_logger
from app.utils.model_calls import calls_outside_runs, stream_counted_as
from app.utils.run_thread import as_run

logger = get_logger(__name__)

MAX_TOOL_ROUNDS = 10


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


# ---------------------------------------------------------------------------
# Prompt resolution
# ---------------------------------------------------------------------------

async def _resolve_system_prompt(
    system_prompt: str | None,
    prompt_id: str | None,
) -> str | None:
    """Return the effective system prompt.

    If *system_prompt* is explicitly provided it wins.  Otherwise, when a
    *prompt_id* is given the matching library row is fetched and its sections
    are merged via ``Prompt.construct_prompt()``.
    """
    if system_prompt:
        return system_prompt
    if not prompt_id:
        return None

    row = await prompt_dal.get_prompt(prompt_id)
    if not row:
        logger.warning("Prompt %s not found; proceeding without system prompt", prompt_id)
        return None

    p = Prompt(**{k: row.get(k, "") for k in (
        "name", "description", "role", "context", "task",
        "constraints", "structure", "examples",
    )})
    merged = p.construct_prompt()
    return merged if merged else None


# ---------------------------------------------------------------------------
# Multimodal message builder: without the tools that ``build_human_message`` tells an agent about
# ---------------------------------------------------------------------------

def _build_human_message(
    message: str,
    attachments: list[dict[str, Any]] | None = None,
) -> HumanMessage:
    """Construct a plain or multimodal HumanMessage."""
    if not attachments:
        return HumanMessage(content=message)

    text_parts: list[str] = [message]
    image_blocks: list[dict[str, Any]] = []

    for att in attachments:
        file_type = att.get("file_type", "")
        name = att.get("original_name", "file")

        if file_type == "image":
            url = att.get("image_url") or att.get("file_url", "")
            image_blocks.extend(image_block(url))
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
        elif file_type == "powerpoint":
            extracted = att.get("extracted_text", "")
            if extracted:
                text_parts.append(f"\n[PowerPoint content – {name}]:\n{extracted}")
        elif file_type == "pdf":
            pdf_text = att.get("extracted_text", "")
            if pdf_text:
                text_parts.append(f"\n[PDF content – {name}]:\n{pdf_text}")
        elif file_type == "document":
            doc_text = att.get("extracted_text", "")
            if doc_text:
                text_parts.append(f"\n[Word document content – {name}]:\n{doc_text}")

    combined_text = "\n".join(text_parts)

    if not image_blocks:
        return HumanMessage(content=combined_text)

    content: list[dict[str, Any]] = [{"type": "text", "text": combined_text}]
    content.extend(image_blocks)
    return HumanMessage(content=content)


# ---------------------------------------------------------------------------
# Tool loading helpers
# ---------------------------------------------------------------------------

async def _load_tools(tool_ids: list[str], *, user_id: str) -> tuple[list[Any], dict[str, Any], Callable[[str], str | None], list[str]]:
    """Load tools by their IDs and return ``(tool_list, tool_map, refused, not_used)``.

    ``refused`` is from ``why_not_run``. ``not_used`` has a sentence for each tool that is not configured.

    Uses the same resolution pipeline as the agent factory.
    """
    from app.features.tools.tool_manager import (
        get_tools_and_instructions_for_node,
        flatten_tools,
    )

    raw_tools, _instructions, metadata, _name_map, _failed = (
        await get_tools_and_instructions_for_node(tool_ids, user_id=user_id)
    )
    tools = flatten_tools(raw_tools)

    tool_map: dict[str, Any] = {}
    for t in tools:
        name = getattr(t, "name", None)
        if name:
            tool_map[name] = t

    not_used = [f"{m['name']} was not used. {m['not_configured']}" for m in metadata if m.get("not_configured")]
    return tools, tool_map, await why_not_run(metadata), not_used


async def _execute_tool_calls_simple(
    tool_calls: list[dict[str, Any]],
    tool_map: dict[str, Any],
    thread_id: str,
    refused: Callable[[str], str | None],
) -> list[Any]:
    """Execute tool calls and return ToolMessage results, for a call that is refused only the reason."""
    from app.graph.nodes.agent_node.tool_execution import execute_tool_calls

    # There is no graph here, and the tools ask the config whose files they may use.
    ran = await as_run(
        {"configurable": {"thread_id": thread_id}},
        execute_tool_calls([c for c in tool_calls if not refused(c["name"])], tool_map, "llm_compare"),
    )
    return [*ran, *(
        ToolMessage(content=why, tool_call_id=c["id"], name=c["name"]) for c in tool_calls if (why := refused(c["name"]))
    )]


# ---------------------------------------------------------------------------
# Main streaming generator
# ---------------------------------------------------------------------------

async def stream_llm_compare(
    llm_config_id: str,
    message: str,
    system_prompt: str | None = None,
    prompt_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    tool_ids: list[str] | None = None,
    *,
    user_id: str,
) -> AsyncIterator[str]:
    """Stream an LLM response for a single config as SSE events.

    Yields:
        ``{"type": "token", "content": "..."}`` for each chunk,
        ``{"type": "tool_call", "name": "...", "args": {...}}`` on tool invocations,
        ``{"type": "tool_result", "name": "...", "content": "..."}`` after tool execution,
        ``{"type": "done"}`` when the response is complete, or
        ``{"type": "error", "message": "..."}`` on failure, and after an answer
        that was given without a chosen tool, because that is not configured.
    """
    try:
        row = await llm_dal.get_llm_config(llm_config_id)
        if not row:
            raise LLMConfigNotFoundError(llm_config_id)

        if makes := await media_kind(row):
            raise WorkflowBuilderError(
                f"'{row['name']}' makes {makes}s, so it cannot be compared here. Please choose a chat model.", status_code=422,
            )

        effective_prompt = await _resolve_system_prompt(system_prompt, prompt_id)

        llm = init_chat_llm_from_db(row)

        tools: list[Any] = []
        tool_map: dict[str, Any] = {}
        not_used: list[str] = []
        if tool_ids:
            tools, tool_map, refused, not_used = await _load_tools(tool_ids, user_id=user_id)
            llm = adapter_for(row).bind_tools(llm, tools)

        messages: list[Any] = []
        if effective_prompt:
            messages.append(SystemMessage(content=effective_prompt))
        messages.append(_build_human_message(message, attachments))

        if not tool_map:
            async for chunk in stream_counted_as("model_comparison", llm.astream(messages)):
                content = (
                    chunk.content
                    if isinstance(chunk.content, str)
                    else str(chunk.content)
                )
                if content:
                    yield _sse_event({"type": "token", "content": content})
        else:
            rounds = 0
            thread_id = f"compare-{uuid.uuid4().hex}"
            private = any(map(is_connected_app, tool_ids or []))
            while rounds < MAX_TOOL_ROUNDS:
                rounds += 1
                with calls_outside_runs("model_comparison"), private_scope(private):
                    response: AIMessage = made_whole(await llm.ainvoke(messages), messages)

                text = response.content
                if isinstance(text, str) and text:
                    yield _sse_event({"type": "token", "content": text})
                elif isinstance(text, list):
                    for block in text:
                        if isinstance(block, str) and block:
                            yield _sse_event({"type": "token", "content": block})
                        elif isinstance(block, dict) and block.get("type") == "text":
                            t = block.get("text", "")
                            if t:
                                yield _sse_event({"type": "token", "content": t})

                if not _has_tool_calls(response):
                    break

                for tc in response.tool_calls:
                    yield _sse_event({
                        "type": "tool_call",
                        "name": tc.get("name", ""),
                        "args": tc.get("args", {}),
                    })

                messages.append(response)
                with private_scope(private):
                    tool_results = await _execute_tool_calls_simple(
                        response.tool_calls, tool_map, thread_id, refused,
                    )
                for tr in tool_results:
                    yield _sse_event({
                        "type": "tool_result",
                        "name": getattr(tr, "name", ""),
                        "content": (
                            tr.content
                            if isinstance(tr.content, str)
                            else str(tr.content)
                        ),
                    })
                    messages.append(tr)

        if not_used:  # last, because the page takes an error for the end
            yield _sse_event({"type": "error", "message": " ".join(not_used)})

    except Exception as exc:
        logger.error(
            "LLM compare stream failed for config %s: %s",
            llm_config_id,
            type(exc).__name__,
        )
        yield _sse_event({"type": "error", "message": str(exc)})

    yield _sse_event({"type": "done"})
