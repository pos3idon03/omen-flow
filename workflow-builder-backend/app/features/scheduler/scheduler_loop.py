"""Async polling loop that checks for due schedules and enqueues execution."""

import asyncio
from datetime import datetime, timezone
from typing import Awaitable, Callable

from app.dal import schedule_dal
from app.features.scheduler.scheduler import compute_next_run
from app.utils.logger import get_logger

logger = get_logger(__name__)

POLL_INTERVAL_SECONDS = 30


async def _process_due_schedules() -> int:
    from app.features.queue.redis_pool import redis_manager

    due = await schedule_dal.get_due_schedules()
    if not due:
        return 0

    enqueued = 0
    for sched in due:
        schedule_id = sched["id"]
        workflow_id = sched["workflow_id"]

        end_at_str = sched.get("end_at")
        if end_at_str:
            end_at = datetime.fromisoformat(end_at_str)
            if end_at.tzinfo is None:
                end_at = end_at.replace(tzinfo=timezone.utc)
            if end_at <= datetime.now(timezone.utc):
                await schedule_dal.disable_schedule(schedule_id)
                logger.info("Schedule expired, disabled: schedule=%s workflow=%s", schedule_id, workflow_id)
                continue

        try:
            next_run = compute_next_run(
                sched["interval_preset"],
                sched.get("cron_expression"),
                datetime.now(timezone.utc),
            )
        except Exception as exc:
            logger.error("Failed to compute next_run for schedule=%s: %s", schedule_id, exc)
            continue

        prompt = sched.get("prompt", "")
        created_by = sched.get("created_by") or ""

        try:
            pool = redis_manager.arq_pool
            # The id names the due time, so queueing it again, because it could not be
            # marked or by another process, finds the same job (arq then returns None).
            job = await pool.enqueue_job(
                "run_scheduled_workflow",
                workflow_id,
                schedule_id,
                prompt,
                created_by,
                _job_id=f"scheduled:{schedule_id}:{sched['next_run_at']}",
            )
            enqueued += job is not None
        except Exception as exc:
            logger.error("Failed to enqueue scheduled run: schedule=%s error=%s", schedule_id, exc)
            continue

        await schedule_dal.mark_executed(schedule_id, next_run)
        logger.info(
            "Scheduled run enqueued: workflow=%s schedule=%s next_run=%s",
            workflow_id, schedule_id, next_run,
        )

    return enqueued


async def run_cycle() -> None:
    """Start the schedules that are due."""
    try:
        enqueued = await _process_due_schedules()
        if enqueued:
            logger.info("Scheduler cycle: %d jobs enqueued", enqueued)
    except Exception as exc:
        logger.error("Scheduler cycle failed: %s", exc)


async def repair_cycle() -> None:
    """Repair answers that were lost, and questions that nobody was asked."""
    from app.features.approvals import approval_resume, unasked_questions

    try:
        await approval_resume.requeue_lost_resumes()
    except Exception as exc:
        logger.error("Approval resumes not checked: error=%s", type(exc).__name__)
    await unasked_questions.ask_where_nobody_was()


async def _repeat(cycle: Callable[[], Awaitable[None]]) -> None:
    while True:
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        try:
            await cycle()
        except Exception as exc:
            logger.error("Scheduler pass failed: pass=%s error=%s", cycle.__name__, type(exc).__name__)


def start() -> list[asyncio.Task]:
    """Schedules and repairs, each in a task of its own: a slow repair holds up no schedule."""
    return [asyncio.create_task(_repeat(cycle)) for cycle in (run_cycle, repair_cycle)]


async def stop(tasks: list[asyncio.Task]) -> None:
    """End both. A repair that has begun to ask a reviewer does that to its end first."""
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
