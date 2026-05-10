"""Edge model defining transitions between nodes."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field


class Edge(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    source_id: uuid.UUID
    target_id: uuid.UUID
    condition: Optional[str] = None
    source_handle: Optional[str] = None
    target_handle: Optional[str] = None
