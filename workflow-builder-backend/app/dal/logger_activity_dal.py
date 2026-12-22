"""Data access layer for workflow observability events."""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from app.dal.database import db_manager
from app.dal.many_rows import all_pages, in_parts
from app.utils import run_records
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "logger_activity"

_DEFAULT_RANGE_DAYS = 7
# All that is read of a row. The others hold whole texts, or nothing.
_COLUMNS = (
    "id,thread_id,workflow_id,workflow_name,source,event_type,actor_name,node_name,node_type,model_name,prompt_tokens,"
    "cached_prompt_tokens,completion_tokens,total_tokens,prompt_tokens_cost,completion_tokens_cost,total_cost,error_payload,"
    "started_at,finished_at,created_at"
)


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
    elif not thread_id:  # one thread is short, and whoever asks about it means all of it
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
    columns: str,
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
    """Write a row, not in the event loop. A run that is stopped meanwhile waits for it, so that its end is not on record
    before what it did."""
    writing = asyncio.ensure_future(asyncio.to_thread(lambda: db_manager.table(TABLE).insert(data).execute()))
    try:
        return (await asyncio.shield(writing)).data[0]
    except asyncio.CancelledError:
        await asyncio.wait({writing})
        raise


_LIVE_LOOKBACK_HOURS = 24


def _hours_ago(hours: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


async def list_last_run_records(*, lookback_hours: int = _LIVE_LOOKBACK_HOURS) -> list[dict[str, Any]]:
    """The newest record of a run's life for each thread that has one since then, the newest first."""
    since = _hours_ago(lookback_hours)
    records = all_pages(lambda: (
        db_manager.table(TABLE)
        .select("id,thread_id,workflow_id,workflow_name,event_type,error_payload,started_at,created_at")
        .gte("created_at", since)
        .in_("event_type", run_records.LIFE)
        .order("created_at", desc=True)
        .order("id")
    ))
    newest: dict[str, dict[str, Any]] = {}
    for record in records:
        newest.setdefault(record["thread_id"], record)
    return list(newest.values())


async def last_nodes(thread_ids: list[str], *, lookback_hours: int = _LIVE_LOOKBACK_HOURS) -> dict[str, str]:
    """The node that began last on each of these threads. One where none did since then is left out."""
    since = _hours_ago(lookback_hours)
    last: dict[str, str] = {}
    for some in in_parts(thread_ids):
        for record in all_pages(lambda: (
            db_manager.table(TABLE)
            .select("id,thread_id,node_name")
            .in_("thread_id", some)
            .gte("created_at", since)
            .eq("event_type", "node_started")
            .order("created_at", desc=True)
            .order("id")
        )):
            last.setdefault(record["thread_id"], record["node_name"])
    return last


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
    def query() -> Any:
        return _build_filtered_query(
            start_date=start_date,
            end_date=end_date,
            workflow_id=workflow_id,
            thread_id=thread_id,
            event_types=event_types,
            ascending=ascending,
            columns=_COLUMNS,
        )

    if limit is not None:
        return query().range(offset, offset + limit - 1).execute().data or []
    return await asyncio.to_thread(all_pages, query)
