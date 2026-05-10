"""Core scheduling logic: compute next run times, CRUD orchestration."""

from datetime import datetime, timedelta, timezone
from typing import Optional

from croniter import croniter
from dateutil.relativedelta import relativedelta

from app.dal import schedule_dal
from app.dtos.schedule_dto import UpsertScheduleRequest, ScheduleResponse
from app.utils.logger import get_logger

logger = get_logger(__name__)

PRESET_DELTAS: dict[str, timedelta | relativedelta] = {
    "1m": timedelta(minutes=1),
    "15m": timedelta(minutes=15),
    "30m": timedelta(minutes=30),
    "1h": timedelta(hours=1),
    "12h": timedelta(hours=12),
    "1d": timedelta(days=1),
    "3d": timedelta(days=3),
    "1w": timedelta(weeks=1),
    "2w": timedelta(weeks=2),
    "1M": relativedelta(months=1),
    "1y": relativedelta(years=1),
}


def compute_next_run(
    interval_preset: str,
    cron_expression: Optional[str],
    from_time: datetime,
) -> datetime:
    if from_time.tzinfo is None:
        from_time = from_time.replace(tzinfo=timezone.utc)

    if interval_preset == "custom":
        if not cron_expression:
            raise ValueError("cron_expression required for custom preset")
        cron = croniter(cron_expression, from_time)
        return cron.get_next(datetime).replace(tzinfo=timezone.utc)

    delta = PRESET_DELTAS.get(interval_preset)
    if delta is None:
        raise ValueError(f"Unknown interval_preset: {interval_preset}")
    return from_time + delta


async def upsert_schedule(
    workflow_id: str,
    request: UpsertScheduleRequest,
    *,
    created_by: str | None = None,
) -> ScheduleResponse:
    start = request.start_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)

    now = datetime.now(timezone.utc)
    base_time = max(start, now)
    next_run = compute_next_run(
        request.interval_preset,
        request.cron_expression,
        base_time,
    )

    data: dict[str, object] = {
        "enabled": True,
        "interval_preset": request.interval_preset,
        "cron_expression": request.cron_expression,
        "prompt": request.prompt,
        "start_at": start.isoformat(),
        "end_at": request.end_at.isoformat() if request.end_at else None,
        "next_run_at": next_run.isoformat(),
    }
    if created_by:
        data["created_by"] = created_by

    row = await schedule_dal.upsert_schedule(workflow_id, data)
    logger.info(
        "Schedule upserted: workflow=%s preset=%s next_run=%s",
        workflow_id, request.interval_preset, next_run,
    )
    return ScheduleResponse(**row)


async def get_schedule(workflow_id: str) -> Optional[ScheduleResponse]:
    row = await schedule_dal.get_schedule(workflow_id)
    if not row:
        return None
    return ScheduleResponse(**row)


async def delete_schedule(workflow_id: str) -> bool:
    deleted = await schedule_dal.delete_schedule(workflow_id)
    if deleted:
        logger.info("Schedule deleted: workflow=%s", workflow_id)
    return deleted
