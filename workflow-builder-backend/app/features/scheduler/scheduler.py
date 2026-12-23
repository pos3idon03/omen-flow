"""Core scheduling logic: compute next run times, CRUD orchestration."""

from datetime import datetime, timedelta, timezone
from typing import Optional

from croniter import croniter
from dateutil.relativedelta import relativedelta

from app.dal import schedule_dal, tool_oauth_dal
from app.dtos.schedule_dto import ScheduleResponse, UpsertScheduleRequest, as_utc
from app.features.auth import user_contacts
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
    """The first time after ``from_time``. The hours of a cron expression are UTC."""
    from_time = as_utc(from_time)

    if interval_preset == "custom":
        if not cron_expression:
            raise ValueError("cron_expression required for custom preset")
        cron = croniter(cron_expression, from_time)
        return cron.get_next(datetime)

    delta = PRESET_DELTAS.get(interval_preset)
    if delta is None:
        raise ValueError(f"Unknown interval_preset: {interval_preset}")
    return from_time + delta


def next_run_after(interval_preset: str, cron_expression: Optional[str], due: datetime, now: datetime) -> datetime:
    """The first time after ``now``, counted from the time that was due: counted from now, each run would be a little later."""
    if interval_preset == "custom":
        return compute_next_run(interval_preset, cron_expression, now)
    delta = PRESET_DELTAS.get(interval_preset)
    if isinstance(delta, timedelta):
        return due + delta * max(1, (now - due) // delta + 1)
    run = compute_next_run(interval_preset, None, due)
    while run <= now:
        run = compute_next_run(interval_preset, None, run)
    return run


async def upsert_schedule(
    workflow_id: str,
    request: UpsertScheduleRequest,
    *,
    created_by: str | None = None,
) -> ScheduleResponse:
    start = request.start_at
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
    data["workflow_fingerprint"], _ = await _fingerprint(workflow_id)

    row = await schedule_dal.upsert_schedule(workflow_id, data)
    logger.info(
        "Schedule upserted: workflow=%s preset=%s next_run=%s",
        workflow_id, request.interval_preset, next_run,
    )
    return await _response(row)


async def get_schedule(workflow_id: str) -> Optional[ScheduleResponse]:
    row = await schedule_dal.get_schedule(workflow_id)
    if not row:
        return None
    return await _response(row)


async def _fingerprint(workflow_id: str) -> tuple[str, bool]:
    from app.features.workflow.workflow_executor import workflow_fingerprint

    return await workflow_fingerprint(workflow_id)


async def _needs_resave(row: dict[str, object]) -> bool:
    """A run uses the tokens of whoever saved the schedule, so only for the workflow that person saw."""
    fingerprint, signs_in = await _fingerprint(str(row["workflow_id"]))
    return signs_in and fingerprint != row.get("workflow_fingerprint")


async def _runs_as(row: dict[str, object]) -> str | None:
    user_id = str(row.get("created_by") or "")
    if not tool_oauth_dal.is_account_id(user_id):  # the dev user and mock users have no row to look up
        return None
    return (await user_contacts.contacts_of([user_id])).get(user_id, ("", ""))[0] or None


async def _response(row: dict[str, object]) -> ScheduleResponse:
    return ScheduleResponse(**row, runs_as=await _runs_as(row), needs_resave=await _needs_resave(row))


async def why_not_run(workflow_id: str, created_by: str) -> str | None:
    """Why a scheduled run for ``created_by`` must not start, or None. Asked before the run, never after it.

    ``created_by`` is whom the job was queued for: the schedule may have been saved by another person since.
    """
    row = await schedule_dal.get_schedule(workflow_id)
    if not row:
        return None
    fingerprint, signs_in = await _fingerprint(workflow_id)
    if not signs_in:
        return None
    who = await _runs_as(row) or "whoever saves it"
    if fingerprint != row.get("workflow_fingerprint"):
        return f"The workflow changed after this schedule was saved. Save the schedule again to run it with the account of {who}."
    if (row.get("created_by") or "") != created_by:
        return f"The schedule was saved again after this run was queued. The next run uses the account of {who}."
    return None


async def delete_schedule(workflow_id: str) -> bool:
    deleted = await schedule_dal.delete_schedule(workflow_id)
    if deleted:
        logger.info("Schedule deleted: workflow=%s", workflow_id)
    return deleted
