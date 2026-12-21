"""Request/Response DTOs for workflow schedule endpoints."""

import uuid
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator


VALID_PRESETS = {
    "1m", "15m", "30m", "1h", "12h",
    "1d", "3d", "1w", "2w", "1M", "1y",
    "custom",
}


def as_utc(moment: datetime) -> datetime:
    """One without a time zone is UTC already."""
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


class UpsertScheduleRequest(BaseModel):
    """Create or replace a workflow schedule."""

    interval_preset: str = Field(
        ...,
        description=(
            "One of the preset interval keys or 'custom'. "
            "Allowed values: '1m', '15m', '30m', '1h', '12h', "
            "'1d', '3d', '1w', '2w', '1M', '1y', 'custom'"
        ),
        examples=["1d", "custom"],
    )
    cron_expression: Optional[str] = Field(
        None,
        description="Cron expression (5-part). Required when interval_preset is 'custom'",
        examples=["0 9 * * 1-5"],
    )
    prompt: str = Field(
        "",
        description="Message sent to the workflow on each scheduled run",
        examples=["Generate the weekly sales report"],
    )
    start_at: datetime = Field(
        ...,
        description="Earliest time the schedule may fire (UTC, ISO 8601)",
        examples=["2025-06-01T09:00:00Z"],
    )
    end_at: Optional[datetime] = Field(
        None,
        description="Optional end time after which the schedule is disabled (UTC, ISO 8601)",
        examples=["2025-12-31T23:59:59Z"],
    )

    @field_validator("start_at", "end_at")
    @classmethod
    def _in_utc(cls, moment: Optional[datetime]) -> Optional[datetime]:
        return as_utc(moment) if moment else None

    @model_validator(mode="after")
    def _validate(self):
        if self.interval_preset not in VALID_PRESETS:
            raise ValueError(f"interval_preset must be one of {sorted(VALID_PRESETS)}")
        if self.interval_preset == "custom" and not self.cron_expression:
            raise ValueError("cron_expression is required when interval_preset is 'custom'")
        if self.end_at and self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class ScheduleResponse(BaseModel):
    """Full schedule record returned by read endpoints."""

    id: uuid.UUID = Field(
        ...,
        description="Unique schedule identifier",
        examples=["f6a7b8c9-0123-defg-4567-890abcdef012"],
    )
    workflow_id: uuid.UUID = Field(
        ...,
        description="Workflow this schedule belongs to",
        examples=["a1b2c3d4-5678-9abc-def0-1234567890ab"],
    )
    enabled: bool = Field(..., description="Whether the schedule is currently active")
    interval_preset: str = Field(
        ...,
        description=(
            "Preset interval key. Allowed values: '1m', '15m', '30m', '1h', '12h', "
            "'1d', '3d', '1w', '2w', '1M', '1y', 'custom'"
        ),
        examples=["1d"],
    )
    cron_expression: Optional[str] = Field(
        None,
        description="Cron expression when interval_preset is 'custom'",
        examples=["0 9 * * 1-5"],
    )
    prompt: str = Field(
        "",
        description="Message sent to the workflow on each scheduled run",
    )
    start_at: datetime = Field(..., description="Schedule start time (UTC)")
    end_at: Optional[datetime] = Field(None, description="Schedule end time (UTC), if set")
    next_run_at: datetime = Field(..., description="Computed next fire time (UTC)")
    last_run_at: Optional[datetime] = Field(None, description="Most recent fire time (UTC), if any")
    created_by: Optional[str] = Field(
        None,
        description="User ID of whoever last saved the schedule: scheduled runs act for this person",
    )
    runs_as: Optional[str] = Field(None, description="Name of whom scheduled runs act for, when known")
    needs_resave: bool = Field(
        False,
        description="The workflow uses a tool that signs in per person and changed since the schedule was saved: "
        "it does not run until the schedule is saved again",
    )
    created_at: datetime = Field(..., description="Creation timestamp (UTC)")
    updated_at: Optional[datetime] = Field(None, description="Last-update timestamp (UTC)")
