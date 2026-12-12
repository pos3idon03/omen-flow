"""Data access layer for workflow observability events."""

from datetime import datetime, timedelta, timezone
from typing import Any

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "logger_activity"

_DEFAULT_RANGE_DAYS = 7

# PostgREST default max rows per request is 1000.
_PAGE_SIZE = 1000


def _default_start_date() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=_DEFAULT_RANGE_DAYS)).isoformat()


def _end_of_day(date_str: str) -> str:
    """Ensure a bare date like '2026-04-04' covers the full day."""
    if "T" not in date_str:
        return f"{date_str}T23:59:59.999999+00:00"
    return date_str


def _apply_filters(
    query: Any,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    workflow_id: str | None = None,
    thread_id: str | None = None,
    event_types: list[str] | None = None,
) -> Any:
    if start_date or end_date:
        if start_date:
            query = query.gte("created_at", start_date)
        if end_date:
            query = query.lte("created_at", _end_of_day(end_date))
    else:
        query = query.gte("created_at", _default_start_date())
    if workflow_id:
        query = query.eq("workflow_id", workflow_id)
    if thread_id:
        query = query.eq("thread_id", thread_id)
    if event_types:
        if len(event_types) == 1:
            query = query.eq("event_type", event_types[0])
        else:
            query = query.in_("event_type", event_types)
    return query


def _build_filtered_query(
    *,
    columns: str = "*",
    start_date: str | None = None,
    end_date: str | None = None,
    workflow_id: str | None = None,
    thread_id: str | None = None,
    event_types: list[str] | None = None,
    ascending: bool = False,
) -> Any:
    query = db_manager.table(TABLE).select(columns)
    query = _apply_filters(
        query,
        start_date=start_date,
        end_date=end_date,
        workflow_id=workflow_id,
        thread_id=thread_id,
        event_types=event_types,
    )
    return query.order("created_at", desc=not ascending)


async def create_activity(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


_LIFECYCLE_EVENT_TYPES = [
    "workflow_started",
    "workflow_resumed",
    "stream_chunk",
    "workflow_completed",
    "workflow_interrupted",
    "workflow_error",
    "workflow_terminated",
]

_LIVE_LOOKBACK_HOURS = 24


async def list_live_run_activities(
    *,
    lookback_hours: int = _LIVE_LOOKBACK_HOURS,
) -> list[dict[str, Any]]:
    """Fetch recent lifecycle events for determining live workflow runs."""
    since = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).isoformat()
    query = (
        db_manager.table(TABLE)
        .select("thread_id,workflow_id,workflow_name,event_type,node_name,error_payload,started_at,created_at")
        .gte("created_at", since)
        .in_("event_type", _LIFECYCLE_EVENT_TYPES)
        .order("created_at", desc=False)
    )
    result = query.execute()
    return result.data or []


async def _fetch_all_pages(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    workflow_id: str | None = None,
    thread_id: str | None = None,
    event_types: list[str] | None = None,
    ascending: bool = False,
) -> list[dict[str, Any]]:
    """Paginate through PostgREST to retrieve all matching rows."""
    all_rows: list[dict[str, Any]] = []
    page_offset = 0
    while True:
        query = _build_filtered_query(
            start_date=start_date,
            end_date=end_date,
            workflow_id=workflow_id,
            thread_id=thread_id,
            event_types=event_types,
            ascending=ascending,
        )
        query = query.range(page_offset, page_offset + _PAGE_SIZE - 1)
        result = query.execute()
        rows = result.data or []
        all_rows.extend(rows)
        if len(rows) < _PAGE_SIZE:
            break
        page_offset += _PAGE_SIZE
    return all_rows


async def list_activities(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    workflow_id: str | None = None,
    thread_id: str | None = None,
    event_types: list[str] | None = None,
    limit: int | None = None,
    offset: int = 0,
    ascending: bool = False,
) -> list[dict[str, Any]]:
    if limit is not None:
        query = _build_filtered_query(
            start_date=start_date,
            end_date=end_date,
            workflow_id=workflow_id,
            thread_id=thread_id,
            event_types=event_types,
            ascending=ascending,
        )
        query = query.range(offset, offset + limit - 1)
        result = query.execute()
        return result.data or []

    return await _fetch_all_pages(
        start_date=start_date,
        end_date=end_date,
        workflow_id=workflow_id,
        thread_id=thread_id,
        event_types=event_types,
        ascending=ascending,
    )
