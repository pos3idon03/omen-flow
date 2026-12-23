"""How long a request waits for its reviewer, and what happens when nobody answers.

A human step says it in minutes (``PERIOD_KEY``), and the request gets its deadline as it is made. After
that the system rejects it as a reviewer would, so the run goes on along the same way. Only
``resolved_via`` and the comment tell the two apart.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

from app.dal import approval_dal
from app.utils.errors import ApprovalOutOfDateError
from app.utils.logger import get_logger

logger = get_logger(__name__)

PERIOD_KEY = "expires_after_minutes"
MAX_MINUTES = 525_600  # one year
EXPIRED = "expired"  # the ``resolved_via`` of an answer that nobody gave
NO_ANSWER = "No answer in time"  # its comment, which the run reads
EXPIRED_MESSAGE = "This request has expired, because nobody answered it in time."
UNATTENDED = 3  # after so many expiries in a row the next request waits for a person
BATCH = 50


def is_period(minutes: Any) -> bool:
    return type(minutes) is int and 1 <= minutes <= MAX_MINUTES  # True is an int too


def deadline(minutes: Any, start: datetime) -> str | None:
    """When a request of ``start`` expires. None, never, also for a stored value that makes no sense."""
    return (start + timedelta(minutes=minutes)).isoformat() if is_period(minutes) else None


def is_expired(approval: dict[str, Any]) -> bool:
    return (approval.get("metadata") or {}).get("resolved_via") == EXPIRED


def is_late(approval: dict[str, Any]) -> bool:
    """Whether its deadline has passed, also while the scheduler has not come to it yet."""
    expires_at = approval.get("expires_at")
    return bool(expires_at) and datetime.fromisoformat(expires_at) <= datetime.now(timezone.utc)


def is_unattended(earlier: list[dict[str, Any]]) -> bool:
    """Whether the last ``UNATTENDED`` answers to these requests, oldest first, all came from nobody.

    A rejection can lead back to the same question, which would go on forever. Requests that were closed
    without an answer say nothing about who is there.
    """
    answered = [
        row for row in earlier
        if row["status"] in ("approved", "rejected") or (row.get("metadata") or {}).get("resolved_via")
    ]
    return len(answered) >= UNATTENDED and all(is_expired(row) for row in answered[-UNATTENDED:])


async def expire_due() -> int:
    """Reject every request whose time has passed. Returns how many.

    Whatever was not rejected here is stepped over, as the oldest come first and could fill every batch: one that
    failed and is still due, and one that was closed another way. For each of the second kind one that is due may
    be missed. The next pass finds it. A full queue ends the pass. Safe in several processes: the first answer wins.
    """
    from app.features.approvals import approval_manager
    from app.features.queue import backpressure

    now = datetime.now(timezone.utc).isoformat()
    expired = passed_over = 0
    while not await backpressure.is_overloaded():
        due = await approval_dal.list_due(now, BATCH, passed_over)
        for approval_id in due:
            try:
                await approval_manager.resolve_approval(
                    approval_id, "rejected", None, NO_ANSWER, resolved_via=EXPIRED,
                )
                expired += 1
                continue
            except (approval_manager.ApprovalAlreadyResolvedError, ApprovalOutOfDateError):
                logger.info("Due approval was closed another way: approval=%s", approval_id)
            except Exception as exc:
                logger.warning("Due approval not rejected: approval=%s error=%s", approval_id, type(exc).__name__)
            passed_over += 1
        if len(due) < BATCH:
            break
    return expired
