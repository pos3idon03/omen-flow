"""Data access layer for videos that were ordered. Migration 095 says what a row may look like.

Times are texts of this app's clock in UTC, all of one form, so that a lease can be compared with the value that was written.
"""

from typing import Any, Optional

from app.dal.database import db_manager

TABLE = "video_jobs"
OPEN = ("ordering", "making")
OVER = ("stored", "failed", "lost")


async def insert(row: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The new row. None when there is one with this id already, which stays."""
    result = db_manager.table(TABLE).upsert(row, on_conflict="id", ignore_duplicates=True).execute()
    return result.data[0] if result.data else None


async def get(job_id: str) -> Optional[dict[str, Any]]:
    result = db_manager.table(TABLE).select("*").eq("id", job_id).execute()
    return result.data[0] if result.data else None


async def list_due(now: str, statuses: tuple[str, ...], limit: int) -> list[dict[str, Any]]:
    """The jobs with one of these ``statuses`` that nobody works on and that are not told, the longest waiting first."""
    result = (
        db_manager.table(TABLE).select("id").eq("told", False).lt("lease_until", now).in_("status", list(statuses))
        .order("lease_until").limit(limit).execute()
    )
    return result.data


async def take(job_id: str, now: str, lease_until: str) -> Optional[dict[str, Any]]:
    """The job, for the one caller that gets it. None when somebody else has it, or it is told."""
    result = (
        db_manager.table(TABLE).update({"lease_until": lease_until, "updated_at": "now()"})
        .eq("id", job_id).eq("told", False).lt("lease_until", now).execute()
    )
    return result.data[0] if result.data else None


async def change(job_id: str, held: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The changed job. None, with nothing changed, when its lease is not the one ``held`` any more."""
    result = (
        db_manager.table(TABLE).update({**data, "updated_at": "now()"}).eq("id", job_id).eq("lease_until", held).execute()
    )
    return result.data[0] if result.data else None


async def callers_of_open(column: str, value: str, since: str) -> list[dict[str, Any]]:
    """The ``caller`` of each video that is being made for whoever this ``column`` names, of those ordered after ``since``."""
    # ``told`` changes nothing, but lets the small index of what is not told be used.
    result = (
        db_manager.table(TABLE).select("caller").eq("told", False).eq(column, value).in_("status", list(OPEN))
        .gt("created_at", since).execute()
    )
    return [row["caller"] for row in result.data]


async def is_ordered(run_id: str) -> bool:
    """Whether the provider has taken an order of this run whose result nobody has got yet."""
    result = (
        db_manager.table(TABLE).select("id").eq("told", False).eq("caller->>run_id", run_id).in_("status", ["making", "stored"])
        .limit(1).execute()
    )
    return bool(result.data)


async def set_caller(job_id: str, caller: dict[str, Any]) -> None:
    db_manager.table(TABLE).update({"caller": caller, "updated_at": "now()"}).eq("id", job_id).execute()


async def claim_cost(job_id: str) -> bool:
    """True once: for the caller that has to record what the job has cost."""
    result = (
        db_manager.table(TABLE).update({"cost_counted": True, "updated_at": "now()"})
        .eq("id", job_id).eq("cost_counted", False).execute()
    )
    return bool(result.data)


async def delete(job_id: str) -> None:
    db_manager.table(TABLE).delete().eq("id", job_id).execute()


async def delete_over(column: str, value: str) -> None:
    """Delete the jobs that are over, of a thread (``thread_id``) or of a plan (``caller->>conversation_id``)."""
    db_manager.table(TABLE).delete().eq(column, value).in_("status", list(OVER)).execute()


async def delete_over_before(created_at: str) -> int:
    """Told or not: one that waits for an answer which nobody gives is never told. Returns how many were deleted."""
    return len(db_manager.table(TABLE).delete().in_("status", list(OVER)).lt("created_at", created_at).execute().data)
