"""TriggerChannel model: globally configured bots and email accounts."""

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.enums import TriggerService


class TriggerChannel(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    channel_type: TriggerService
    name: str
    config: dict[str, Any] = Field(default_factory=dict)
    llm_config_id: Optional[uuid.UUID] = None
    is_active: bool = False
    event_key: Optional[str] = None
    watch_resource: Optional[str] = None
    watch_expiration: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = None
