"""Async polling loop that checks for due schedules and enqueues execution."""

import asyncio
from datetime import datetime, timezone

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
            await pool.enqueue_job(
                "run_scheduled_workflow",
                workflow_id,
                schedule_id,
                prompt,
                created_by,
            )
            enqueued += 1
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
    """One pass: start due schedules, then repair lost answers and questions that nobody was asked."""
    from app.features.approvals import approval_resume, unasked_questions

    try:
        enqueued = await _process_due_schedules()
        if enqueued:
            logger.info("Scheduler cycle: %d jobs enqueued", enqueued)
    except Exception as exc:
        logger.error("Scheduler cycle failed: %s", exc)
    try:
        await approval_resume.requeue_lost_resumes()
    except Exception as exc:
        logger.error("Approval resumes not checked: error=%s", type(exc).__name__)
    await unasked_questions.ask_where_nobody_was()


async def scheduler_loop() -> None:
    while True:
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        await run_cycle()
