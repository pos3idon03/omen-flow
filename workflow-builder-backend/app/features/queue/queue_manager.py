"""Queue manager: validates rate limits and backpressure then enqueues jobs."""

from typing import Any

from arq.constants import (
    default_queue_name,
    in_progress_key_prefix,
    job_key_prefix,
    result_key_prefix,
)

from app.features.queue import backpressure, rate_limiter
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import pause_gate, thread_lock
from app.features.workflow.run_event_stream import mark_plan_asked, mark_queued, owner_of
from app.utils.errors import BackpressureError, RateLimitExceededError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def ensure_within_limits(channel_id: str, channel_type: str, event_payload: dict[str, Any]) -> None:
    """Count a message. ``RateLimitExceededError`` when there are too many.

    The sender's own limit is checked first so one person cannot use up the channel's.
    """
    subject = rate_limiter.limit_subject(channel_type, event_payload)
    if subject and not await rate_limiter.check_sender_limit(channel_id, subject):
        raise RateLimitExceededError(channel_id)
    if not await rate_limiter.check_rate_limit(channel_id):
        raise RateLimitExceededError(channel_id)


async def enqueue_workflow_trigger(
    channel_id: str,
    channel_type: str,
    message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
    *,
    attachments: list[dict[str, Any]] | None = None,
    job_id: str | None = None,
    expects_pending: bool = False,
) -> dict[str, Any]:
    """Enqueue a routed-trigger job after passing rate-limit and backpressure.

    ``job_id`` makes queueing idempotent: an id that already exists counts as
    queued. ``expects_pending`` tells the job the message was only accepted
    because a question was open.
    """
    await ensure_within_limits(channel_id, channel_type, event_payload)

    if await backpressure.is_overloaded():
        raise BackpressureError()

    pool = redis_manager.arq_pool
    options: dict[str, Any] = {}
    if job_id:
        options["_job_id"] = job_id
    if expects_pending:
        options["expects_pending"] = True
    job = await pool.enqueue_job(
        "run_routed_trigger",
        channel_id,
        channel_type,
        message,
        sender_info,
        event_payload,
        attachments,
        **options,
    )
    if job is None:  # arq: this job id already exists
        logger.info("Routed trigger already queued: channel=%s type=%s", channel_id, channel_type)
        return {"job_id": job_id, "channel_id": channel_id}
    logger.info("Enqueued routed trigger: job=%s channel=%s type=%s", job.job_id, channel_id, channel_type)
    return {"job_id": job.job_id, "channel_id": channel_id}


async def enqueue_user_workflow(
    run_id: str,
    workflow_id: str,
    message: str,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    user_id: str | None = None,
    *,
    interrupt_id: str | None = None,
    is_admin: bool = False,
) -> dict[str, Any]:
    """Enqueue a user-initiated workflow execution.

    ``interrupt_id`` and ``is_admin`` are as in ``pause_gate.AppAnswer``.
    Raises ``ReviewerRequiredError`` when the thread waits for a reviewer,
    ``QuestionNotShownError`` when it waits for an answer to another question than
    ``interrupt_id``, ``NoQuestionError`` when that one is gone, ``ActionTooLongError``
    when the message would approve what could not be shown in full, and ``ThreadBusyError`` while it still has a run.
    """
    await pause_gate.ensure_typed_allowed(
        thread_id, message, pause_gate.AppAnswer(interrupt_id, is_admin), user_id,
    )
    await thread_lock.ensure_free(thread_id)
    if await backpressure.is_overloaded():
        raise BackpressureError()

    if thread_id:
        asker = await owner_of(thread_id) if await pause_gate.takes_text(thread_id) else None
        await mark_queued(run_id, thread_id, asker)
    pool = redis_manager.arq_pool
    job = await pool.enqueue_job(
        "run_user_workflow",
        run_id,
        workflow_id,
        message,
        thread_id,
        attachments,
        user_id,
        interrupt_id=interrupt_id,
        is_admin=is_admin,
    )
    logger.info("Enqueued user workflow: job=%s run=%s workflow=%s", job.job_id, run_id, workflow_id)
    return {"job_id": job.job_id, "run_id": run_id}


class QueueReplyLostError(Exception):
    """The queue did not confirm a job: it may or may not have been stored."""


async def enqueue_user_resume(
    run_id: str,
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None = None,
    user_id: str | None = None,
    *,
    job_id: str | None = None,
    approval_id: str | None = None,
    interrupt_id: str | None = None,
    is_admin: bool = False,
    target_type: str = "workflow",
) -> dict[str, Any]:
    """Enqueue a user-initiated resume of a workflow, or of the agent with the id ``workflow_id``.

    ``job_id`` makes queueing idempotent: an id that already exists counts as queued.
    ``interrupt_id`` is the only pause the job may answer, for ``approval_id``. For
    a typed answer it and ``is_admin`` are as in ``pause_gate.AppAnswer``.
    Raises ``QueueReplyLostError`` when the job may have been stored; after any
    other error it was certainly not. Without an approval the answer was typed:
    ``ReviewerRequiredError``, ``QuestionNotShownError`` and ``ActionTooLongError``
    as in ``enqueue_user_workflow``, ``ThreadBusyError`` while the thread still has a
    run, ``NoQuestionError`` when nothing was asked.
    """
    if not approval_id:
        await pause_gate.ensure_typed_allowed(
            thread_id, human_input, pause_gate.AppAnswer(interrupt_id, is_admin), user_id,
        )
        await thread_lock.ensure_free(thread_id)
        await pause_gate.ensure_question(thread_id)
    if await backpressure.is_overloaded():
        raise BackpressureError()

    if not approval_id:  # an approval says itself which question it is for
        await mark_queued(run_id, thread_id, await owner_of(thread_id))
    pool = redis_manager.arq_pool
    answered: dict[str, Any] = {"interrupt_id": interrupt_id}
    answered |= {"approval_id": approval_id} if approval_id else {"is_admin": is_admin}
    if target_type != "workflow":
        answered["target_type"] = target_type
    try:
        job = await pool.enqueue_job(
            "run_user_resume",
            run_id,
            workflow_id,
            thread_id,
            human_input,
            attachments,
            user_id,
            _job_id=job_id,
            **answered,
        )
    except Exception as exc:
        raise QueueReplyLostError(type(exc).__name__) from exc
    if job is None:  # arq: this job id already exists
        logger.warning("User resume already queued: job=%s thread=%s", job_id, thread_id)
        return {"job_id": job_id, "run_id": run_id}
    logger.info("Enqueued user resume: job=%s run=%s thread=%s", job.job_id, run_id, thread_id)
    return {"job_id": job.job_id, "run_id": run_id}


async def is_job_gone(job_id: str) -> bool:
    """Whether the job waits nowhere, runs nowhere and has no result, so its id is free again."""
    pool = redis_manager.arq_pool
    keys = (job_key_prefix, in_progress_key_prefix, result_key_prefix)
    if await pool.exists(*(f"{prefix}{job_id}" for prefix in keys)):
        return False
    return await pool.zscore(default_queue_name, job_id) is None


async def enqueue_rag_extraction(store_id: str) -> dict[str, Any]:
    """Enqueue a RAG extraction job for the given store."""
    if await backpressure.is_overloaded():
        raise BackpressureError()

    pool = redis_manager.arq_pool
    job = await pool.enqueue_job("run_rag_extraction", store_id)
    logger.info("Enqueued RAG extraction: job=%s store=%s", job.job_id, store_id)
    return {"job_id": job.job_id, "store_id": store_id}


async def enqueue_deep_agent_execute(
    run_id: str,
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str = "",
    origin: str | None = None,
) -> dict[str, Any]:
    """Enqueue a deep-agent plan execution on the worker."""
    from app.features.agents import waiting_steps  # which queues jobs here

    if await backpressure.is_overloaded():
        raise BackpressureError()

    await mark_plan_asked(run_id)
    await mark_queued(run_id, waiting_steps.plan_thread(conversation_id))
    pool = redis_manager.arq_pool
    job = await pool.enqueue_job(
        "run_deep_agent_execute",
        run_id,
        plan,
        conversation_id,
        user_id,
        original_intent,
        origin,
    )
    logger.info(
        "Enqueued deep agent execute: job=%s run=%s conversation=%s",
        job.job_id, run_id, conversation_id,
    )
    return {"job_id": job.job_id, "run_id": run_id}


async def enqueue_deep_agent_resume(
    run_id: str,
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str,
    resume_from_step: int,
    user_answer: str,
    prior_context: str = "",
    origin: str | None = None,
    *,
    step_response: str | None = None,
    completed_before: int = 0,
    job_id: str | None = None,
) -> dict[str, Any]:
    """Enqueue a deep-agent plan resume on the worker.

    With ``step_response`` the step ``resume_from_step`` has been done, with this
    result, and is not run. ``job_id`` makes queueing idempotent. Raises
    ``QueueReplyLostError`` when the job may have been stored; after any other
    error it was certainly not. Without it this is the user's answer:
    ``QuestionStoppedError`` when the plan that asked was stopped.
    """
    from app.features.agents import waiting_steps

    asker = None
    if step_response is None:
        asker = await waiting_steps.asker_of(plan, conversation_id, resume_from_step)
    if await backpressure.is_overloaded():
        raise BackpressureError()

    await mark_plan_asked(run_id)
    await mark_queued(run_id, waiting_steps.plan_thread(conversation_id), asker)
    pool = redis_manager.arq_pool
    try:
        job = await pool.enqueue_job(
            "run_deep_agent_resume",
            run_id,
            plan,
            conversation_id,
            user_id,
            original_intent,
            resume_from_step,
            user_answer,
            prior_context,
            origin,
            _job_id=job_id,
            **({} if step_response is None else {
                "step_response": step_response, "completed_before": completed_before,
            }),
        )
    except Exception as exc:
        raise QueueReplyLostError(type(exc).__name__) from exc
    if job is None:  # arq: this job id already exists
        logger.warning("Deep agent resume already queued: job=%s run=%s", job_id, run_id)
        return {"job_id": job_id, "run_id": run_id}
    logger.info(
        "Enqueued deep agent resume: job=%s run=%s conversation=%s",
        job.job_id, run_id, conversation_id,
    )
    return {"job_id": job.job_id, "run_id": run_id}


async def enqueue_memory_extraction(
    workflow_id: str,
    thread_id: str,
    node_outputs: list[dict[str, Any]],
    user_message: str = "",
) -> dict[str, Any]:
    """Enqueue a memory extraction job for a completed workflow run."""
    pool = redis_manager.arq_pool
    job = await pool.enqueue_job(
        "run_memory_extraction", workflow_id, thread_id, node_outputs, user_message,
    )
    logger.info("Enqueued memory extraction: job=%s workflow=%s", job.job_id, workflow_id)
    return {"job_id": job.job_id, "workflow_id": workflow_id}


async def enqueue_memory_consolidation(
    workflow_id: str,
    org_id: str,
) -> dict[str, Any]:
    """Enqueue a memory consolidation job for a workflow."""
    pool = redis_manager.arq_pool
    job = await pool.enqueue_job(
        "run_memory_consolidation", workflow_id, org_id,
    )
    logger.info("Enqueued memory consolidation: job=%s workflow=%s", job.job_id, workflow_id)
    return {"job_id": job.job_id, "workflow_id": workflow_id}


async def get_queue_stats() -> dict[str, Any]:
    """Aggregate stats for the monitoring endpoint."""
    bp_stats = await backpressure.get_backpressure_stats()
    return {
        "queue_depth": bp_stats["queue_depth"],
        "backpressure_threshold": bp_stats["threshold"],
        "is_overloaded": bp_stats["is_overloaded"],
    }
