"""Suite Runner: orchestrates multi-scenario test runs with mock tools and trace collection.

Supports both workflows and standalone agents. Collects execution traces,
runs evaluators, and produces a health scorecard.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage

from app.dal import simulator_dal as dal
from app.features.simulator.mock_tool_provider import TraceCollector, get_mock_response
from app.features.simulator.trace_evaluator import evaluate_trace
from app.features.simulator.static_analyzer import (
    analyze_agent,
    analyze_workflow,
)
from app.features.tracing.tracing_projects import (
    SIMULATOR_PROJECT,
    project_scope,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data, default=str)}\n\n"


async def _invoke_workflow_dry_run(
    workflow_id: str,
    message: str,
    attachments: list[dict[str, Any]] | None = None,
) -> tuple[str, float, list[dict[str, Any]]]:
    """Run a workflow in dry-run mode, collecting tool traces.

    Returns (response_text, latency_seconds, tool_traces).
    """
    from app.features.workflow.workflow_compiler import compile_workflow
    from app.features.workflow.workflow_manager import get_manifest
    from app.features.workflow.workflow_executor import _build_human_message

    manifest = await get_manifest(workflow_id)
    for node in manifest.get("nodes", []):
        node_config = node.get("config", {})
        if node_config is None:
            node_config = {}
        node_config["_simulator_dry_run"] = True
        node["config"] = node_config

    compiled, manifest = await compile_workflow(workflow_id, manifest=manifest)

    thread_id = f"sim_v2_{uuid.uuid4().hex[:12]}"
    state_config = manifest.get("state_config", {})
    human_msg = _build_human_message(message, attachments)

    query = {
        "messages": [human_msg],
        "query_parts": {},
        "max_iterations": state_config.get("max_iterations", 20),
        "invocations": {},
        "actions": [],
        "current_turn": 0,
        "thread_id": thread_id,
        "run_id": thread_id,
        "workflow_id": workflow_id,
        "workflow_name": manifest.get("name", ""),
        "channel_type": "simulator_v2",
        "soul_summary": "",
        "next_nodes": [],
        "pending_guard_approval": [],
        "approved_guard_tools": [],
        "handled_guard_ids": [],
        "requester_user_id": "",
    }

    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": state_config.get("max_iterations", 25) * 4,
    }

    node_outputs: list[dict[str, Any]] = []
    trace_collector = TraceCollector()
    t0 = time.monotonic()

    with project_scope(SIMULATOR_PROJECT):
        try:
            async for chunk in compiled.astream(query, config=config, stream_mode="updates"):
                for node_name, node_data in chunk.items():
                    output: dict[str, Any] = {"node": node_name}
                    if isinstance(node_data, dict):
                        if "messages" in node_data:
                            for msg in reversed(node_data["messages"]):
                                if isinstance(msg, AIMessage):
                                    content = getattr(msg, "content", "")
                                    if isinstance(content, list):
                                        text_parts = [p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"]
                                        content = "\n".join(text_parts)
                                    if content:
                                        output["response"] = content
                                    tool_calls = getattr(msg, "tool_calls", None)
                                    if tool_calls:
                                        for tc in tool_calls:
                                            trace_collector.record_tool_call(
                                                tool_name=tc.get("name", ""),
                                                tool_args=tc.get("args", {}),
                                                tool_response=get_mock_response("", tc.get("name", "")).get("status", "mock"),
                                                latency_ms=0.0,
                                            )
                                    break
                    node_outputs.append(output)
        except Exception as exc:
            logger.warning("Workflow dry-run invocation failed: %s", exc)
            node_outputs.append({
                "node": "__error__",
                "response": f"Execution error: {exc}",
            })

    latency = time.monotonic() - t0
    response = ""
    for output in reversed(node_outputs):
        if "response" in output:
            text = output["response"]
            if isinstance(text, str) and text.strip():
                response = text.strip()
                break
    if not response:
        response = "No response generated"

    return response, latency, trace_collector.get_traces()


async def _invoke_agent_dry_run(
    agent_id: str,
    message: str,
    attachments: list[dict[str, Any]] | None = None,
) -> tuple[str, float, list[dict[str, Any]]]:
    """Run a standalone agent in dry-run mode, collecting tool traces.

    Returns (response_text, latency_seconds, tool_traces).
    """
    from app.dal import agent_dal
    from app.graph.nodes.agent_node import create_agent_node
    from app.features.workflow.agent_tester import (
        _compile_agent_graph,
        _build_initial_state,
        _build_agent_run_config,
        _build_human_message,
    )

    agent_row = await agent_dal.get_agent(agent_id)
    if not agent_row:
        return f"Agent '{agent_id}' not found", 0.0, []

    config = agent_row.get("config", {}) or {}
    agent_name = agent_row.get("name", "standalone_agent")
    config["node_name"] = agent_name
    config["_simulator_dry_run"] = True
    max_iterations: int = config.get("max_iterations", 10)

    try:
        agent_callable = await create_agent_node(config)
    except Exception as exc:
        return f"Failed to build agent: {exc}", 0.0, []

    compiled = await _compile_agent_graph(agent_callable)
    thread_id = f"sim_v2_ag_{uuid.uuid4().hex[:8]}"
    run_config = _build_agent_run_config(thread_id, max_iterations)

    state = _build_initial_state(
        [],
        message,
        attachments,
        max_iterations=max_iterations,
    )

    trace_collector = TraceCollector()
    t0 = time.monotonic()

    with project_scope(SIMULATOR_PROJECT):
        try:
            async for chunk in compiled.astream(state, config=run_config, stream_mode="updates"):
                for node_name, node_data in chunk.items():
                    if isinstance(node_data, dict) and "messages" in node_data:
                        for msg in reversed(node_data["messages"]):
                            if isinstance(msg, AIMessage):
                                tool_calls = getattr(msg, "tool_calls", None)
                                if tool_calls:
                                    for tc in tool_calls:
                                        trace_collector.record_tool_call(
                                            tool_name=tc.get("name", ""),
                                            tool_args=tc.get("args", {}),
                                            tool_response=get_mock_response("", tc.get("name", "")).get("status", "mock"),
                                            latency_ms=0.0,
                                        )
                                break
        except Exception as exc:
            logger.warning("Agent dry-run invocation failed: %s", exc)

    latency = time.monotonic() - t0

    try:
        state_snapshot = await compiled.aget_state(run_config)
        messages = (state_snapshot.values or {}).get("messages", [])
        for msg in reversed(messages):
            if isinstance(msg, AIMessage):
                content = getattr(msg, "content", "")
                if isinstance(content, list):
                    text_parts = [p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"]
                    content = "\n".join(text_parts)
                if content and content.strip():
                    return content.strip(), latency, trace_collector.get_traces()
    except Exception as exc:
        logger.warning("Failed to extract agent state: %s", exc)

    return "No response generated", latency, trace_collector.get_traces()


def _aggregate_results(
    scenario_results: list[dict[str, Any]],
) -> tuple[int, int, float, dict[str, Any]]:
    """Compute pass/fail, overall score and summary."""
    total = len(scenario_results)
    if not total:
        return 0, 0, 0.0, {}

    passed = sum(1 for r in scenario_results if r.get("passed"))
    failed = total - passed
    overall_score = round((passed / total * 100), 2)

    avg_latency = sum(r.get("latency_s", 0.0) for r in scenario_results) / total
    avg_eval_score = sum(r.get("eval_score", 0.0) for r in scenario_results) / total

    summary = {
        "avg_latency_s": round(avg_latency, 2),
        "avg_eval_score": round(avg_eval_score, 4),
        "total_tool_calls": sum(len(r.get("traces", [])) for r in scenario_results),
        "scenarios_run": total,
    }
    return passed, failed, overall_score, summary


async def run_suite_stream(
    suite_id: str,
    run_label: str | None = None,
) -> AsyncIterator[str]:
    """Execute a test suite and stream SSE progress events.

    1. Loads the suite configuration
    2. Optionally runs static analysis
    3. For each scenario: invokes in dry-run mode, collects traces, runs evaluators
    4. Aggregates results and persists the run
    """
    suite = await dal.get_suite(suite_id)
    if not suite:
        yield _sse_event({"type": "error", "message": "Test suite not found."})
        return

    entity_type = suite["entity_type"]
    entity_id = suite["entity_id"]
    scenarios = suite.get("scenarios", [])
    evaluators = suite.get("evaluators", [])
    settings = suite.get("settings", {})

    if not scenarios:
        yield _sse_event({"type": "error", "message": "No scenarios defined in this suite."})
        return

    run_row = await dal.create_run({
        "suite_id": suite_id,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "status": "running",
        "total_scenarios": len(scenarios),
        "run_label": run_label,
        "started_at": datetime.now(timezone.utc).isoformat(),
    })
    run_id = str(run_row["id"])
    yield _sse_event({"type": "run_started", "run_id": run_id, "total": len(scenarios)})

    static_result = None
    if settings.get("run_static_analysis", True):
        try:
            if entity_type == "workflow":
                from app.features.workflow.workflow_manager import get_manifest
                manifest = await get_manifest(entity_id)
                static_result = await analyze_workflow(manifest)
            else:
                from app.dal import agent_dal
                agent_row = await agent_dal.get_agent(entity_id)
                if agent_row:
                    agent_config = agent_row.get("config", {}) or {}
                    agent_config["name"] = agent_row.get("name", "")
                    static_result = await analyze_agent(agent_config)

            if static_result:
                yield _sse_event({
                    "type": "static_analysis",
                    "passed": static_result.passed,
                    "error_count": static_result.error_count,
                    "warning_count": static_result.warning_count,
                })
        except Exception as exc:
            logger.warning("Static analysis failed (non-fatal): %s", exc)

    scenario_results: list[dict[str, Any]] = []

    for idx, scenario in enumerate(scenarios):
        input_message = scenario.get("input_message", "")
        expected_output = scenario.get("expected_output", "")
        input_attachments = scenario.get("input_attachments")

        yield _sse_event({
            "type": "progress",
            "completed": idx,
            "total": len(scenarios),
            "current_scenario": input_message[:100],
        })

        try:
            if entity_type == "workflow":
                actual_output, latency_s, traces = await _invoke_workflow_dry_run(
                    entity_id, input_message, input_attachments,
                )
            else:
                actual_output, latency_s, traces = await _invoke_agent_dry_run(
                    entity_id, input_message, input_attachments,
                )
        except Exception as exc:
            logger.error("Scenario %d execution failed: %s", idx, exc)
            actual_output = f"Execution error: {exc}"
            latency_s = 0.0
            traces = []

        trace_eval = None
        if evaluators:
            try:
                trace_eval = await evaluate_trace(traces, evaluators, actual_output)
            except Exception as exc:
                logger.warning("Trace evaluation failed for scenario %d: %s", idx, exc)

        scenario_passed = True
        eval_score = 1.0
        if trace_eval:
            scenario_passed = trace_eval.overall_passed
            eval_score = trace_eval.overall_score

        result_dict: dict[str, Any] = {
            "scenario_index": idx,
            "input_message": input_message,
            "expected_output": expected_output,
            "actual_output": actual_output,
            "passed": scenario_passed,
            "eval_score": eval_score,
            "latency_s": round(latency_s, 2),
            "traces": traces,
            "eval_results": trace_eval.to_dict() if trace_eval else None,
            "tool_sequence": [t["tool_name"] for t in traces],
        }
        scenario_results.append(result_dict)

        yield _sse_event({
            "type": "scenario_result",
            "index": idx,
            "passed": scenario_passed,
            "score": eval_score,
            "latency_s": round(latency_s, 2),
            "tool_count": len(traces),
        })

    passed, failed, overall_score, summary = _aggregate_results(scenario_results)

    health_score = overall_score
    if static_result and not static_result.passed:
        health_score = max(0, health_score - 10)

    await dal.update_run(run_id, {
        "status": "completed",
        "passed": passed,
        "failed": failed,
        "overall_score": overall_score,
        "health_score": health_score,
        "results": scenario_results,
        "eval_results": {
            "evaluators_used": len(evaluators),
            "per_scenario": [r.get("eval_results") for r in scenario_results],
        },
        "static_analysis": static_result.to_dict() if static_result else None,
        "summary": summary,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    })

    yield _sse_event({
        "type": "done",
        "run_id": run_id,
        "overall_score": overall_score,
        "health_score": health_score,
        "passed": passed,
        "failed": failed,
        "total": len(scenarios),
        "summary": summary,
    })


async def run_suite_inline(suite_id: str, run_label: str | None = None) -> dict[str, Any]:
    """Non-streaming variant — runs all scenarios and returns the final result."""
    results: list[str] = []
    async for event_str in run_suite_stream(suite_id, run_label):
        results.append(event_str)

    last_event = results[-1] if results else ""
    if last_event.startswith("data: "):
        try:
            data = json.loads(last_event[6:].strip())
            if data.get("type") == "done":
                run = await dal.get_run(data["run_id"])
                return run or data
            return data
        except json.JSONDecodeError:
            pass
    return {"status": "failed", "message": "No valid result produced"}
