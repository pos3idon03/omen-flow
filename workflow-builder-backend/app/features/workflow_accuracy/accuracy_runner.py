"""Orchestrates running golden scenarios against a compiled workflow.

Compiles the workflow once, invokes it for each scenario with a fresh
thread, judges each output via the accuracy LLM judge, aggregates
results and persists the run.  Supports both SSE streaming and inline
(non-streaming) execution.
"""

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage

from app.dal import workflow_accuracy_dal as dal
from app.dal import storage_dal
from app.features.workflow.workflow_compiler import compile_workflow
from app.features.workflow.workflow_executor import _build_human_message
from app.features.workflow_accuracy.accuracy_judge import (
    AccuracyJudgement,
    evaluate_scenario,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

_MAX_SCENARIOS = dal.MAX_SCENARIOS_PER_WORKFLOW


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data, default=str)}\n\n"


async def _refresh_attachment_urls(attachments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Regenerate signed URLs for stored attachments before invocation."""
    refreshed: list[dict[str, Any]] = []
    for att in attachments:
        sp = att.get("storage_path")
        if sp:
            try:
                new_url = await storage_dal.get_signed_url(sp)
                att = {**att, "file_url": new_url}
                if att.get("image_url"):
                    att["image_url"] = new_url
            except Exception as exc:
                logger.warning("Failed to refresh signed URL for %s: %s", sp, exc)
        refreshed.append(att)
    return refreshed


def _build_scenario_input(
    message: str,
    manifest: dict[str, Any],
    thread_id: str,
    workflow_id: str,
    attachments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the initial state dict for a single scenario invocation."""
    human_msg = _build_human_message(message, attachments)
    state_config = manifest.get("state_config", {})
    return {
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
        "channel_type": "simulator",
        "soul_summary": "",
        "next_nodes": [],
        "pending_guard_approval": [],
        "approved_guard_tools": [],
        "handled_guard_ids": [],
        "requester_user_id": "",
    }


def _extract_response(node_outputs: list[dict[str, Any]]) -> str:
    """Extract the final text response from streamed node outputs."""
    for output in reversed(node_outputs):
        if "response" in output:
            text = output["response"]
            if isinstance(text, str):
                text = text.strip().strip("\u200b").strip()
            if text:
                return text
    return "No response generated"


async def _invoke_workflow(
    compiled: Any,
    manifest: dict[str, Any],
    message: str,
    workflow_id: str,
    attachments: list[dict[str, Any]] | None = None,
) -> tuple[str, float]:
    """Run a compiled graph for a single scenario, return (response, latency_s)."""
    thread_id = f"sim_{uuid.uuid4().hex[:12]}"
    query = _build_scenario_input(message, manifest, thread_id, workflow_id, attachments=attachments)
    state_config = manifest.get("state_config", {})
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": state_config.get("max_iterations", 25) * 4,
    }

    node_outputs: list[dict[str, Any]] = []
    t0 = time.monotonic()
    try:
        async for chunk in compiled.astream(query, config=config, stream_mode="updates"):
            for node_name, node_data in chunk.items():
                output: dict[str, Any] = {"node": node_name}
                if isinstance(node_data, dict) and "messages" in node_data:
                    for msg in reversed(node_data["messages"]):
                        if isinstance(msg, AIMessage) and getattr(msg, "content", None):
                            output["response"] = msg.content
                            break
                node_outputs.append(output)
    except Exception as exc:
        logger.warning("Scenario invocation failed: %s", exc)
        node_outputs.append({
            "node": "__error__",
            "response": f"Workflow execution error: {exc}",
        })

    latency = time.monotonic() - t0
    return _extract_response(node_outputs), latency


def _aggregate_results(
    scenario_results: list[dict[str, Any]],
) -> tuple[int, int, float, dict[str, Any]]:
    """Compute pass/fail counts, overall score and summary from results."""
    total = len(scenario_results)
    passed = sum(1 for r in scenario_results if r["passed"])
    failed = total - passed
    overall_score = round((passed / total * 100) if total else 0.0, 2)

    avg_correctness = 0.0
    avg_completeness = 0.0
    avg_quality = 0.0
    avg_latency = 0.0

    for r in scenario_results:
        avg_latency += r.get("latency_s", 0.0)
        for dim in r.get("dimensions", []):
            name = dim.get("name", "").lower()
            if "correct" in name:
                avg_correctness += dim.get("score", 0.0)
            elif "complete" in name:
                avg_completeness += dim.get("score", 0.0)
            elif "quality" in name:
                avg_quality += dim.get("score", 0.0)

    if total:
        avg_correctness /= total
        avg_completeness /= total
        avg_quality /= total
        avg_latency /= total

    summary = {
        "avg_correctness": round(avg_correctness, 4),
        "avg_completeness": round(avg_completeness, 4),
        "avg_quality": round(avg_quality, 4),
        "avg_latency_s": round(avg_latency, 2),
    }
    return passed, failed, overall_score, summary


def _judgement_to_dict(
    judgement: AccuracyJudgement,
    scenario: dict[str, Any],
    actual_output: str,
    latency_s: float,
) -> dict[str, Any]:
    return {
        "scenario_id": str(scenario["id"]),
        "input_message": scenario["input_message"],
        "expected_output": scenario["expected_output"],
        "actual_output": actual_output,
        "passed": judgement.passed,
        "score": judgement.overall_score,
        "dimensions": [
            {"name": d.name, "score": d.score, "explanation": d.explanation}
            for d in judgement.dimensions
        ],
        "explanation": judgement.explanation,
        "latency_s": round(latency_s, 2),
    }


async def run_accuracy_stream(
    workflow_id: str,
    run_label: str | None = None,
    scenario_ids: list[str] | None = None,
) -> AsyncIterator[str]:
    """Execute all golden scenarios and stream SSE progress events."""
    scenarios = await dal.list_scenarios(workflow_id, status="approved")
    if scenario_ids:
        id_set = set(scenario_ids)
        scenarios = [s for s in scenarios if str(s["id"]) in id_set]
    scenarios = scenarios[:_MAX_SCENARIOS]

    if not scenarios:
        yield _sse_event({"type": "error", "message": "No approved scenarios found."})
        return

    run_row = await dal.create_run({
        "workflow_id": workflow_id,
        "status": "running",
        "total_scenarios": len(scenarios),
        "run_label": run_label,
        "started_at": datetime.now(timezone.utc).isoformat(),
    })
    run_id = str(run_row["id"])
    yield _sse_event({"type": "run_started", "run_id": run_id, "total": len(scenarios)})

    try:
        compiled, manifest = await compile_workflow(workflow_id)
    except Exception as exc:
        logger.error("Failed to compile workflow %s for accuracy run: %s", workflow_id, exc)
        await dal.update_run(run_id, {
            "status": "failed",
            "completed_at": datetime.now(timezone.utc).isoformat(),
        })
        yield _sse_event({"type": "error", "message": f"Compilation failed: {exc}"})
        return

    scenario_results: list[dict[str, Any]] = []

    for idx, scenario in enumerate(scenarios):
        yield _sse_event({
            "type": "progress",
            "completed": idx,
            "total": len(scenarios),
            "current_scenario": scenario["input_message"][:100],
        })

        input_atts = scenario.get("input_attachments") or []
        if input_atts:
            input_atts = await _refresh_attachment_urls(input_atts)

        actual_output, latency_s = await _invoke_workflow(
            compiled, manifest, scenario["input_message"], workflow_id,
            attachments=input_atts or None,
        )

        expected_atts = scenario.get("expected_output_attachments") or []
        if expected_atts:
            expected_atts = await _refresh_attachment_urls(expected_atts)

        judgement = await evaluate_scenario(
            input_message=scenario["input_message"],
            expected_output=scenario["expected_output"],
            actual_output=actual_output,
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            expected_output_attachments=expected_atts or None,
        )

        result_dict = _judgement_to_dict(judgement, scenario, actual_output, latency_s)
        scenario_results.append(result_dict)

        yield _sse_event({
            "type": "scenario_result",
            "index": idx,
            "passed": judgement.passed,
            "score": judgement.overall_score,
            "scenario_id": str(scenario["id"]),
        })

    passed, failed, overall_score, summary = _aggregate_results(scenario_results)

    await dal.update_run(run_id, {
        "status": "completed",
        "passed": passed,
        "failed": failed,
        "overall_score": overall_score,
        "results": scenario_results,
        "summary": summary,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    })

    yield _sse_event({
        "type": "done",
        "run_id": run_id,
        "overall_score": overall_score,
        "passed": passed,
        "failed": failed,
        "total": len(scenarios),
        "summary": summary,
    })


async def run_accuracy_inline(
    workflow_id: str,
    run_label: str | None = None,
    scenario_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Non-streaming variant — runs all scenarios and returns the final result."""
    scenarios = await dal.list_scenarios(workflow_id, status="approved")
    if scenario_ids:
        id_set = set(scenario_ids)
        scenarios = [s for s in scenarios if str(s["id"]) in id_set]
    scenarios = scenarios[:_MAX_SCENARIOS]

    if not scenarios:
        return {"status": "failed", "message": "No approved scenarios found."}

    run_row = await dal.create_run({
        "workflow_id": workflow_id,
        "status": "running",
        "total_scenarios": len(scenarios),
        "run_label": run_label,
        "started_at": datetime.now(timezone.utc).isoformat(),
    })
    run_id = str(run_row["id"])

    try:
        compiled, manifest = await compile_workflow(workflow_id)
    except Exception as exc:
        await dal.update_run(run_id, {
            "status": "failed",
            "completed_at": datetime.now(timezone.utc).isoformat(),
        })
        return {"status": "failed", "message": f"Compilation failed: {exc}"}

    scenario_results: list[dict[str, Any]] = []

    for scenario in scenarios:
        input_atts = scenario.get("input_attachments") or []
        if input_atts:
            input_atts = await _refresh_attachment_urls(input_atts)

        actual_output, latency_s = await _invoke_workflow(
            compiled, manifest, scenario["input_message"], workflow_id,
            attachments=input_atts or None,
        )

        expected_atts = scenario.get("expected_output_attachments") or []
        if expected_atts:
            expected_atts = await _refresh_attachment_urls(expected_atts)

        judgement = await evaluate_scenario(
            input_message=scenario["input_message"],
            expected_output=scenario["expected_output"],
            actual_output=actual_output,
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            expected_output_attachments=expected_atts or None,
        )
        scenario_results.append(
            _judgement_to_dict(judgement, scenario, actual_output, latency_s),
        )

    passed, failed, overall_score, summary = _aggregate_results(scenario_results)

    await dal.update_run(run_id, {
        "status": "completed",
        "passed": passed,
        "failed": failed,
        "overall_score": overall_score,
        "results": scenario_results,
        "summary": summary,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    })

    row = await dal.get_run(run_id)
    return row or {"status": "completed", "run_id": run_id}
