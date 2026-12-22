"""Observability models for workflow execution activity."""

from datetime import datetime

from pydantic import BaseModel


class LoggerActivityRecord(BaseModel):
    id: str = ""
    workflow_id: str | None = None
    workflow_name: str = ""
    thread_id: str
    source: str = "workflow"
    event_type: str
    actor_name: str = ""
    node_name: str = ""
    node_type: str = ""
    model_name: str = ""
    prompt_tokens: int = 0
    cached_prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_cost: float = 0.0
    prompt_tokens_cost: float = 0.0
    completion_tokens_cost: float = 0.0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime | None = None
