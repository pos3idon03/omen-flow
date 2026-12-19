"""Evaluation orchestration: trigger, run, and query evaluations."""

from typing import Any

from app.dal import evaluation_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def trigger_evaluation(
    thread_id: str,
    workflow_id: str,
    trace_id: str | None = None,
    path_taken: list[str] | None = None,
    *,
    user_message: str = "",
    final_response: str = "",
    workflow_name: str = "",
    phoenix_project: str = "",
    node_outputs: list[dict[str, Any]] | None = None,
) -> str:
    """Create a pending evaluation and enqueue the judge job.

    Returns the evaluation row ID.
    """
    row = await evaluation_dal.create_evaluation(
        thread_id=thread_id,
        workflow_id=workflow_id,
        trace_id=trace_id,
        path_taken=path_taken,
        user_message=user_message,
        final_response=final_response,
        workflow_name=workflow_name,
    )
    eval_id = row["id"]
    logger.info(
        "Evaluation created: id=%s thread=%s workflow=%s",
        eval_id, thread_id, workflow_id,
    )

    try:
        from app.features.queue.queue_manager import ensure_stored
        from app.features.queue.redis_pool import redis_manager

        pool = redis_manager.arq_pool
        job_id = f"evaluation:{eval_id}"
        job = await pool.enqueue_job(
            "run_evaluation",
            str(eval_id),
            trace_id,
            thread_id,
            workflow_id,
            path_taken or [],
            user_message,
            final_response,
            workflow_name,
            phoenix_project,
            node_outputs or [],
            _job_id=job_id,
        )
        await ensure_stored(job, job_id)
        logger.info("Evaluation job enqueued: eval_id=%s", eval_id)
    except Exception as exc:
        logger.warning(
            "Failed to enqueue evaluation job (running inline): %s", exc,
        )
        await run_evaluation_inline(
            str(eval_id), trace_id, thread_id, workflow_id, path_taken or [],
            user_message=user_message,
            final_response=final_response,
            workflow_name=workflow_name,
            phoenix_project=phoenix_project,
            node_outputs=node_outputs,
        )

    return str(eval_id)


async def run_evaluation_task(
    ctx: dict,
    eval_id: str,
    trace_id: str | None,
    thread_id: str,
    workflow_id: str,
    path_taken: list[str],
    user_message: str = "",
    final_response: str = "",
    workflow_name: str = "",
    phoenix_project: str = "",
    node_outputs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Arq worker task: run the LLM judge and persist results."""
    return await run_evaluation_inline(
        eval_id, trace_id, thread_id, workflow_id, path_taken,
        user_message=user_message,
        final_response=final_response,
        workflow_name=workflow_name,
        phoenix_project=phoenix_project,
        node_outputs=node_outputs,
    )


async def run_evaluation_inline(
    eval_id: str,
    trace_id: str | None,
    thread_id: str,
    workflow_id: str,
    path_taken: list[str],
    *,
    user_message: str = "",
    final_response: str = "",
    workflow_name: str = "",
    phoenix_project: str = "",
    node_outputs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute the LLM judge and persist results (can run inline or via worker)."""
    from app.features.evaluation.llm_judge import evaluate_trace
    from app.features.workflow.pdf_policy import guard_of_workflow

    try:
        result = await evaluate_trace(
            trace_id, thread_id, workflow_id, path_taken,
            user_message=user_message,
            final_response=final_response,
            workflow_name=workflow_name,
            phoenix_project=phoenix_project,
            node_outputs=node_outputs,
            pii_guard_config=await guard_of_workflow(workflow_id),
        )
        dimensions = [
            {"name": d.name, "score": d.score, "explanation": d.explanation}
            for d in result.dimensions
        ]
        persist_status = result.status
        await evaluation_dal.update_evaluation(
            eval_id,
            overall_score=result.overall_score,
            dimensions=dimensions,
            status=persist_status,
        )
        logger.info(
            "Evaluation %s: id=%s score=%s", persist_status, eval_id, result.overall_score,
        )
        return {"status": persist_status, "overall_score": result.overall_score}
    except Exception as exc:
        logger.error("Evaluation failed: id=%s error=%s", eval_id, type(exc).__name__)
        await evaluation_dal.update_evaluation(
            eval_id, status="failed",
        )
        return {"status": "failed", "error": type(exc).__name__}


async def get_evaluation(thread_id: str) -> dict[str, Any] | None:
    """Retrieve the latest evaluation for a thread."""
    return await evaluation_dal.get_evaluation_by_thread(thread_id)
