"""Data access for agent-trust evaluations and RAG ground-truth / eval runs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.dal.database import db_manager

TRUST_TABLE = "evaluations"
RAG_QUESTIONS_TABLE = "rag_ground_truth_questions"
RAG_RESULTS_TABLE = "rag_evaluation_results"


# ---------------------------------------------------------------------------
# Agent trust evaluations (workflow / chat panel)
# ---------------------------------------------------------------------------


async def create_evaluation(
    thread_id: str,
    workflow_id: str,
    trace_id: str | None = None,
    path_taken: list[str] | None = None,
    *,
    user_message: str = "",
    final_response: str = "",
    workflow_name: str = "",
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "thread_id": thread_id,
        "workflow_id": workflow_id,
        "trace_id": trace_id,
        "path_taken": path_taken or [],
        "status": "pending",
    }
    if user_message:
        data["user_message"] = user_message
    if final_response:
        data["final_response"] = final_response
    if workflow_name:
        data["workflow_name"] = workflow_name
    result = db_manager.table(TRUST_TABLE).insert(data).execute()
    return result.data[0]


async def update_evaluation(
    eval_id: str,
    *,
    overall_score: float | None = None,
    dimensions: list[dict[str, Any]] | None = None,
    status: str = "completed",
) -> dict[str, Any]:
    data: dict[str, Any] = {"status": status}
    if overall_score is not None:
        data["overall_score"] = overall_score
    if dimensions is not None:
        data["dimensions"] = dimensions
    if status in ("completed", "failed"):
        data["completed_at"] = datetime.now(timezone.utc).isoformat()
    result = (
        db_manager.table(TRUST_TABLE)
        .update(data)
        .eq("id", eval_id)
        .execute()
    )
    return result.data[0] if result.data else {}


async def get_evaluation_by_thread(thread_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(TRUST_TABLE)
        .select("*")
        .eq("thread_id", thread_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_evaluations_by_workflow(workflow_id: str) -> list[dict[str, Any]]:
    """Batch-fetch all completed evaluations for a workflow."""
    result = (
        db_manager.table(TRUST_TABLE)
        .select("thread_id,overall_score,dimensions,path_taken,status,created_at")
        .eq("workflow_id", workflow_id)
        .eq("status", "completed")
        .order("created_at", desc=True)
        .execute()
    )
    return list(result.data or [])


# ---------------------------------------------------------------------------
# RAG ground-truth questions
# ---------------------------------------------------------------------------


async def list_questions(
    rag_store_id: str,
    *,
    status: str | None = None,
) -> list[dict[str, Any]]:
    q = (
        db_manager.table(RAG_QUESTIONS_TABLE)
        .select("*")
        .eq("rag_store_id", rag_store_id)
    )
    if status is not None:
        q = q.eq("status", status)
    result = q.order("created_at", desc=True).execute()
    return list(result.data or [])


async def create_question(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(RAG_QUESTIONS_TABLE).insert(data).execute()
    return result.data[0]


async def update_question(
    rag_store_id: str,
    question_id: str,
    data: dict[str, Any],
) -> dict[str, Any] | None:
    result = (
        db_manager.table(RAG_QUESTIONS_TABLE)
        .update(data)
        .eq("id", question_id)
        .eq("rag_store_id", rag_store_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_question(rag_store_id: str, question_id: str) -> bool:
    result = (
        db_manager.table(RAG_QUESTIONS_TABLE)
        .delete()
        .eq("id", question_id)
        .eq("rag_store_id", rag_store_id)
        .execute()
    )
    return bool(result.data)


async def create_questions_batch(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not rows:
        return []
    result = db_manager.table(RAG_QUESTIONS_TABLE).insert(rows).execute()
    return list(result.data or [])


# ---------------------------------------------------------------------------
# RAG evaluation runs (history, baselines)
# ---------------------------------------------------------------------------


async def save_evaluation_result(
    rag_store_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    insert_data: dict[str, Any] = {
        "rag_store_id": rag_store_id,
        "results": payload.get("results", []),
        "summary": payload.get("summary", {}),
    }
    if "regression_alerts" in payload:
        insert_data["regression_alerts"] = payload["regression_alerts"]
    if payload.get("run_label") is not None:
        insert_data["run_label"] = payload["run_label"]
    if "config_snapshot" in payload:
        insert_data["config_snapshot"] = payload["config_snapshot"]
    result = db_manager.table(RAG_RESULTS_TABLE).insert(insert_data).execute()
    return result.data[0]


async def get_latest_evaluation(rag_store_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(RAG_RESULTS_TABLE)
        .select("*")
        .eq("rag_store_id", rag_store_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_baseline(rag_store_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(RAG_RESULTS_TABLE)
        .select("*")
        .eq("rag_store_id", rag_store_id)
        .eq("is_baseline", True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_evaluation_runs(
    rag_store_id: str,
    *,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    end = offset + max(limit, 1) - 1
    result = (
        db_manager.table(RAG_RESULTS_TABLE)
        .select("*")
        .eq("rag_store_id", rag_store_id)
        .order("created_at", desc=True)
        .range(offset, end)
        .execute()
    )
    return list(result.data or [])


async def get_evaluation_run(run_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(RAG_RESULTS_TABLE)
        .select("*")
        .eq("id", run_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def set_baseline(run_id: str, rag_store_id: str) -> bool:
    db_manager.table(RAG_RESULTS_TABLE).update({"is_baseline": False}).eq(
        "rag_store_id", rag_store_id
    ).execute()
    result = (
        db_manager.table(RAG_RESULTS_TABLE)
        .update({"is_baseline": True})
        .eq("id", run_id)
        .eq("rag_store_id", rag_store_id)
        .execute()
    )
    return bool(result.data)


async def delete_evaluation_run(run_id: str) -> None:
    db_manager.table(RAG_RESULTS_TABLE).delete().eq("id", run_id).execute()
