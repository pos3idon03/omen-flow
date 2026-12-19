"""Node tester: runs an individual agent node in isolation for testing."""

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph

from app.dal import node_dal, workflow_dal
from app.utils.llm_compat import detect_vendor, is_written_call
from app.features.tracing.tracing_projects import get_testing_project_name, project_scope
from app.features.guardrails.pii_guardrails import guard_in_run, output_to_show
from app.features.observability import activity_manager
from app.features.shared_files import names
from app.features.workflow.agent_text import NO_RESPONSE, answer_in, doubts_told
from app.features.workflow.human_message import build_human_message
from app.features.workflow.llm_provider import model_in_use
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.agent_node.modes import works_in_parts
from app.graph.state import IN_APP, WorkflowState
from app.utils.errors import NodeNotFoundError, PIIDetectedError, WorkflowBuilderError, text_for_people
from app.utils.image_upload import extract_and_upload_images
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs
from app.utils.run_thread import as_run

logger = get_logger(__name__)


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data)}\n\n"


def _build_initial_state(
    message: str,
    attachments: list[dict[str, Any]] | None = None,
    *,
    max_iterations: int = 10,
) -> dict[str, Any]:
    """Build a minimal WorkflowState dict for the single-node test graph."""
    human_msg = build_human_message(message, attachments)
    return {
        "messages": [human_msg],
        "query_parts": {},
        "max_iterations": max_iterations,
        "invocations": {},
        "actions": [],
        "current_turn": 0,
        "next_nodes": [],
        "channel_type": IN_APP,
    }


async def run_agent_node_test_stream(
    node_id: str,
    message: str,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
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
    if workflow_id := node_row.get("workflow_id"):  # as in ``compile_workflow``
        workflow = await workflow_dal.get_workflow(workflow_id) or {}
        nodes = await node_dal.list_nodes_by_workflow(workflow_id)
        config["pii_guard_config"] = guard_in_run(workflow.get("pii_guard_config"), nodes, config.get("pii_guard_config"))

    from app.features.channels.file_processor import read_new_files
    if attachments:
        reading = read_new_files(
            attachments, requester_user_id, config.get("pdf_ocr_mode"), config.get("pii_guard_config"),
            keep_unreadable=False,
        )
        async for event in reading:
            attachments = event.get("attachments", attachments)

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

    await as_run(run_config, asyncio.to_thread(names.give, attachments))
    initial_state = _build_initial_state(message, attachments, max_iterations=max_iterations)
    full_response_parts: list[str] = []
    node_name = node_row.get("name", "test_agent")
    started_at = datetime.now(UTC)
    last_llm_output: AIMessage | None = None
    node_output_messages: list[Any] | None = None
    doubts: list[str] = []
    shown = output_to_show(config.get("pii_guard_config"))
    in_parts = works_in_parts(config.get("execution_mode"))  # see ``agent_tester``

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
                    # The model is asked again for a call that it wrote as text, see ``llm_compat``.
                    if isinstance(output, AIMessage) and not (is_written_call(output.content) and not output.tool_calls):
                        try:
                            output = shown(output) if shown else output
                        except PIIDetectedError:
                            continue  # nothing of it is shown, and the agent is told so by its guard
                        last_llm_output = output
                        has_tools = bool(getattr(output, "tool_calls", None))
                        text = extract_text_content(output.content)
                        if text:
                            if has_tools:
                                yield _sse_event({"type": "thinking", "content": text})
                            elif not in_parts:
                                full_response_parts.append(text)
                                yield _sse_event({"type": "chunk", "content": text})

                elif kind == "on_chain_end" and event.get("name") == "agent":
                    output = event.get("data", {}).get("output", {})
                    doubts = doubts_told(output)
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

        answer = answer_in(node_output_messages or []).message if in_parts else last_llm_output
        if answer:
            answer = await as_run(run_config, extract_and_upload_images(answer))

        final_text = ""
        if in_parts:
            if final_text := answer_in([*(node_output_messages or []), answer]).text:
                yield _sse_event({"type": "chunk", "content": final_text})
        elif answer and getattr(answer, "content", None):
            final_text = extract_text_content(answer.content)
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
        if missing := [line for line in doubts if line not in final_text]:
            notice = "\n\n" + "\n".join(missing)
            final_text += notice
            yield _sse_event({"type": "chunk", "content": notice})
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
        logger.error("Agent test execution failed: %s", name_for_logs(exc))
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
        llm_cfg = await model_in_use(config.get("llm_config"), may_make_images=True)
        model_name = llm_cfg.get("name") or ""
        usage = await activity_manager.extract_usage_details(
            last_llm_output,
            configured_vendor_name=detect_vendor(llm_cfg),
            configured_model_name=model_name,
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
        logger.warning("Failed to log node test activity: %s", type(exc).__name__)
