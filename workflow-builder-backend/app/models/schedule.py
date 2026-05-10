"""Workflow schedule internal model."""

import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field

IntervalPreset = Literal[
    "1m", "15m", "30m", "1h", "12h",
    "1d", "3d", "1w", "2w", "1M", "1y",
    "custom",
]


class ScheduleConfig(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    workflow_id: uuid.UUID
    enabled: bool = True
    interval_preset: IntervalPreset
    cron_expression: Optional[str] = None
    prompt: str = ""
    start_at: datetime
    end_at: Optional[datetime] = None
    next_run_at: datetime
    last_run_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: Optional[datetime] = None
