"""Async polling loop that checks for due schedules and enqueues execution."""

import asyncio
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from app.dal import schedule_dal
from app.dtos.schedule_dto import as_utc
from app.features.scheduler.scheduler import next_run_after
from app.utils.logger import get_logger

logger = get_logger(__name__)

POLL_INTERVAL_SECONDS = 30


async def _process_due_schedules() -> int:
    enqueued = 0
    for sched in await schedule_dal.get_due_schedules():
        try:
            enqueued += await _process(sched)
        except Exception as exc:  # the next ones are still due
            logger.error("Schedule not processed: schedule=%s error=%s", sched["id"], type(exc).__name__)
    return enqueued


async def _process(sched: dict[str, Any]) -> bool:
    """Queue the run that is due and set the next time. False when it was queued before, or the schedule is over."""
    from app.features.queue.queue_manager import ensure_stored
    from app.features.queue.redis_pool import redis_manager

    schedule_id = sched["id"]
    workflow_id = sched["workflow_id"]

    end_at_str = sched.get("end_at")
    if end_at_str and as_utc(datetime.fromisoformat(end_at_str)) <= datetime.now(timezone.utc):
        await schedule_dal.disable_schedule(schedule_id)
        logger.info("Schedule expired, disabled: schedule=%s workflow=%s", schedule_id, workflow_id)
        return False

    next_run = next_run_after(
        sched["interval_preset"], sched.get("cron_expression"),
        as_utc(datetime.fromisoformat(sched["next_run_at"])), datetime.now(timezone.utc),
    )
    # The id names the due time, so queueing it again, because it could not be
    # marked or by another process, finds the same job (arq then returns None).
    job_id = f"scheduled:{schedule_id}:{sched['next_run_at']}"
    job = await redis_manager.arq_pool.enqueue_job(
        "run_scheduled_workflow",
        workflow_id,
        schedule_id,
        sched.get("prompt", ""),
        sched.get("created_by") or "",
        _job_id=job_id,
    )
    await ensure_stored(job, job_id)  # else it stays due, and the next cycle tries again
    await schedule_dal.mark_executed(schedule_id, next_run)
    logger.info(
        "Scheduled run enqueued: workflow=%s schedule=%s next_run=%s",
        workflow_id, schedule_id, next_run,
    )
    return job is not None


async def run_cycle() -> None:
    """Start the schedules that are due."""
    try:
        enqueued = await _process_due_schedules()
        if enqueued:
            logger.info("Scheduler cycle: %d jobs enqueued", enqueued)
    except Exception as exc:
        logger.error("Scheduler cycle failed: %s", exc)


async def expire_cycle() -> None:
    """Reject the approvals that nobody answered in time."""
    from app.features.approvals import approval_expiry

    try:
        if expired := await approval_expiry.expire_due():
            logger.info("Approvals expired: %d", expired)
    except Exception as exc:
        logger.error("Due approvals not checked: error=%s", type(exc).__name__)


async def repair_cycle() -> None:
    """Repair answers that were lost, and questions that nobody was asked. Forget what is too old."""
    from app.features.approvals import approval_resume, unasked_questions
    from app.features.tools.connected_apps import flow as connected_apps
    from app.features.workflow import finished_plans, run_origin

    try:
        await approval_resume.requeue_lost_resumes()
    except Exception as exc:
        logger.error("Approval resumes not checked: error=%s", type(exc).__name__)
    try:
        await run_origin.remove_old_origins()
    except Exception as exc:
        logger.error("Old origins not removed: error=%s", type(exc).__name__)
    try:
        await finished_plans.remove_old_records()
    except Exception as exc:
        logger.error("Records of finished plans not removed: error=%s", type(exc).__name__)
    try:
        await connected_apps.remove_ended()
    except Exception as exc:
        logger.error("Ended accounts of apps not removed: error=%s", type(exc).__name__)
    await unasked_questions.ask_where_nobody_was()


async def _repeat(cycle: Callable[[], Awaitable[None]]) -> None:
    while True:
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        try:
            await cycle()
        except Exception as exc:
            logger.error("Scheduler pass failed: pass=%s error=%s", cycle.__name__, type(exc).__name__)


def start() -> list[asyncio.Task]:
    """Schedules, deadlines and repairs, each in a task of its own: a slow repair holds up nothing else."""
    return [asyncio.create_task(_repeat(cycle)) for cycle in (run_cycle, expire_cycle, repair_cycle)]


async def stop(tasks: list[asyncio.Task]) -> None:
    """End them all. A repair that has begun to ask a reviewer does that to its end first."""
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
