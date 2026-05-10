"""Workflow, WorkflowState, and WorkflowMemory internal models."""

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.edge import Edge
from app.models.nodes import NodeContainer


class WorkflowMemory(BaseModel):
    short_term: dict[str, Any] = Field(default_factory=dict)
    long_term: dict[str, Any] = Field(default_factory=dict)
    db_url: str = ""


class WorkflowState(BaseModel):
    messages: list[dict[str, Any]] = Field(default_factory=list)
    query_parts: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = 20
    invocations: dict[str, int] = Field(default_factory=dict)
    actions: list[str] = Field(default_factory=list)

    def add_turn_round(self, turn_data: dict[str, Any]) -> None:
        self.messages.append(turn_data)


class Workflow(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str = ""
    description: str = ""
    nodes: NodeContainer = Field(default_factory=NodeContainer)
    edges: list[Edge] = Field(default_factory=list)
    state: WorkflowState = Field(default_factory=WorkflowState)
    memory: WorkflowMemory = Field(default_factory=WorkflowMemory)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: Optional[datetime] = None
