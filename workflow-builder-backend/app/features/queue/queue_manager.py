"""Queue manager: validates rate limits and backpressure then enqueues jobs."""

import uuid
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


class QueueReplyLostError(Exception):
    """The queue did not confirm a job: it may or may not have been stored."""


async def ensure_stored(job: Any, job_id: str) -> None:
    """arq says None for a job that exists, but also when the connection broke as it was stored.

    Raises ``QueueReplyLostError`` then. The job needs an id for this, given as ``_job_id``.
    """
    if job is not None:
        return
    try:
        is_gone = await is_job_gone(job_id)
    except Exception as exc:
        raise QueueReplyLostError(type(exc).__name__) from exc
    if is_gone:
        raise QueueReplyLostError("not found after it was queued")
    logger.warning("Already queued: job=%s", job_id)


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
    because a question was open. Raises ``QueueReplyLostError`` when the job may not have been stored.
    """
    if await backpressure.is_overloaded():  # before the limit: the service sends it again, which would count each time
        raise BackpressureError()
    await ensure_within_limits(channel_id, channel_type, event_payload)

    pool = redis_manager.arq_pool
    job_id = job_id or uuid.uuid4().hex
    job = await pool.enqueue_job(
        "run_routed_trigger",
        channel_id,
        channel_type,
        message,
        sender_info,
        event_payload,
        attachments,
        _job_id=job_id,
        **({"expects_pending": True} if expects_pending else {}),
    )
    await ensure_stored(job, job_id)
    logger.info("Enqueued routed trigger: job=%s channel=%s type=%s", job_id, channel_id, channel_type)
    return {"job_id": job_id, "channel_id": channel_id}


async def enqueue_user_workflow(
    run_id: str,
    workflow_id: str | None,
    message: str,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    user_id: str | None = None,
    *,
    interrupt_id: str | None = None,
    is_admin: bool = False,
    target_type: str = "workflow",
    may_use_all: bool | None = None,
    route: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enqueue a message for a workflow, or for the agent with the id ``workflow_id``.

    With ``route`` nobody knows yet for which: the worker finds it out (``chat_route.find``).

    The job has the id of the run, so that ``is_job_waiting`` can tell about it.
    ``interrupt_id`` and ``is_admin`` are as in ``pause_gate.AppAnswer``, and ``may_use_all`` as in
    ``owner_rights.ensure_may_still_run``.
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
        "run_chat_route" if route else "run_user_workflow",
        run_id,
        workflow_id,
        message,
        thread_id,
        attachments,
        user_id,
        interrupt_id=interrupt_id,
        is_admin=is_admin,
        _job_id=run_id,
        **({} if target_type == "workflow" else {"target_type": target_type}),
        **({} if may_use_all is None else {"may_use_all": may_use_all}),
        **({"route": route} if route else {}),
    )
    await ensure_stored(job, run_id)
    logger.info("Enqueued user workflow: run=%s workflow=%s", run_id, workflow_id)
    return {"job_id": run_id, "run_id": run_id}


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
    may_use_all: bool | None = None,
) -> dict[str, Any]:
    """Enqueue a user-initiated resume of a workflow, or of the agent with the id ``workflow_id``.

    ``job_id``, or the id of the run, makes queueing idempotent: an id that already exists counts as queued.
    ``interrupt_id`` is the only pause the job may answer, for ``approval_id``. For
    a typed answer it and ``is_admin`` are as in ``pause_gate.AppAnswer``, and ``may_use_all`` as in
    ``owner_rights.ensure_may_still_run``.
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
    if may_use_all is not None:
        answered["may_use_all"] = may_use_all
    try:
        job = await pool.enqueue_job(
            "run_user_resume",
            run_id,
            workflow_id,
            thread_id,
            human_input,
            attachments,
            user_id,
            _job_id=job_id or run_id,
            **answered,
        )
    except Exception as exc:
        raise QueueReplyLostError(type(exc).__name__) from exc
    await ensure_stored(job, job_id or run_id)
    logger.info("Enqueued user resume: job=%s run=%s thread=%s", job_id or run_id, run_id, thread_id)
    return {"job_id": job_id or run_id, "run_id": run_id}


async def is_job_waiting(job_id: str) -> bool:
    """Whether the job is queued or at work, also one that a crashed worker left: arq starts it again."""
    pool = redis_manager.arq_pool
    if await pool.exists(f"{job_key_prefix}{job_id}", f"{in_progress_key_prefix}{job_id}"):
        return True
    return await pool.zscore(default_queue_name, job_id) is not None


async def is_job_gone(job_id: str) -> bool:
    """Whether the job waits nowhere, runs nowhere and has no result, so its id is free again."""
    return not await is_job_waiting(job_id) and not await redis_manager.arq_pool.exists(f"{result_key_prefix}{job_id}")


async def enqueue_rag_extraction(store_id: str) -> dict[str, Any]:
    """Enqueue a RAG extraction job for the given store."""
    if await backpressure.is_overloaded():
        raise BackpressureError()

    pool = redis_manager.arq_pool
    job_id = uuid.uuid4().hex
    await ensure_stored(await pool.enqueue_job("run_rag_extraction", store_id, _job_id=job_id), job_id)
    logger.info("Enqueued RAG extraction: job=%s store=%s", job_id, store_id)
    return {"job_id": job_id, "store_id": store_id}


async def enqueue_planning(job_name: str, run_id: str, conversation_id: str, **what: Any) -> None:
    """Enqueue the making of a plan (``run_deep_agent_plan``), an agent's prompt (``run_agent_planner``),
    or a workflow (``run_workflow_planner``).

    The conversation has what the person wrote, so the job gets none of it. It has the id of the run. Stop treats
    it as a plan: no graph runs on its thread.
    """
    from app.features.agents import waiting_steps  # which queues jobs here

    if await backpressure.is_overloaded():
        raise BackpressureError()
    await mark_queued(run_id, waiting_steps.plan_thread(conversation_id))
    job = await redis_manager.arq_pool.enqueue_job(job_name, run_id, conversation_id, _job_id=run_id, **what)
    await ensure_stored(job, run_id)
    logger.info("Enqueued planning: job=%s run=%s conversation=%s", job_name, run_id, conversation_id)


async def enqueue_deep_agent_execute(
    run_id: str,
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str = "",
    origin: str | None = None,
    rights: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enqueue a deep-agent plan execution on the worker. The job has the id of the run.

    ``rights`` are those of whoever starts it, with the arguments ``user_id`` and ``may_use_all`` of
    ``owner_rights.ensure_may_still_run``. The worker looks again.
    """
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
        _job_id=run_id,
        **({"rights": rights} if rights else {}),
    )
    await ensure_stored(job, run_id)
    logger.info("Enqueued deep agent execute: run=%s conversation=%s", run_id, conversation_id)
    return {"job_id": run_id, "run_id": run_id}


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
    step_error: str | None = None,
    job_id: str | None = None,
    asker: str | None = None,
    rights: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enqueue a deep-agent plan resume on the worker.

    With ``step_response`` the step ``resume_from_step`` has been done, with this
    result, and is not run. ``step_error`` says why it failed. ``job_id`` makes queueing idempotent. Raises
    ``QueueReplyLostError`` when the job may have been stored; after any other
    error it was certainly not. Without it this is the user's answer, to the run ``asker`` if that is known:
    ``QuestionStoppedError`` when the plan that asked was stopped. ``rights`` are as in
    ``enqueue_deep_agent_execute``.
    """
    from app.features.agents import waiting_steps

    if step_response is None:
        asker = await waiting_steps.asker_of(plan, conversation_id, resume_from_step, asker)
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
            _job_id=job_id or run_id,
            **({} if step_response is None else {
                "step_response": step_response, "completed_before": completed_before,
                **({"step_error": step_error} if step_error else {}),
            }),
            **({"rights": rights} if rights else {}),
        )
    except Exception as exc:
        raise QueueReplyLostError(type(exc).__name__) from exc
    await ensure_stored(job, job_id or run_id)
    logger.info("Enqueued deep agent resume: job=%s run=%s conversation=%s", job_id or run_id, run_id, conversation_id)
    return {"job_id": job_id or run_id, "run_id": run_id}


async def get_queue_stats() -> dict[str, Any]:
    """Aggregate stats for the monitoring endpoint."""
    bp_stats = await backpressure.get_backpressure_stats()
    return {
        "queue_depth": bp_stats["queue_depth"],
        "backpressure_threshold": bp_stats["threshold"],
        "is_overloaded": bp_stats["is_overloaded"],
    }
