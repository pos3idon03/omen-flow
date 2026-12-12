"""Request/Response DTOs for the deep-agent orchestrator endpoints."""

import json
import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from app.dtos.execution_dto import StopOutcome


# ── Plan request / response ────────────────────────────────────

class DeepAgentPlanMessage(BaseModel):
    """Single message in the planning conversation."""

    role: str = Field(
        ...,
        description="Message role: user or assistant",
        examples=["user"],
    )
    content: str = Field(
        ...,
        description="Message content",
    )


class DeepAgentPlanRequest(BaseModel):
    """Kick off or refine a deep-agent plan."""

    intent: str = Field(
        ...,
        min_length=1,
        description="User's ad-hoc request",
        examples=["Research competitors and draft a summary email"],
    )
    conversation_id: Optional[str] = Field(
        None,
        description="Existing conversation ID for multi-turn planning",
    )
    conversation_history: list[DeepAgentPlanMessage] = Field(
        default_factory=list,
        description="Prior messages for context",
    )
    agent_ids: Optional[list[str]] = Field(
        None,
        description="Restrict planning to these agent UUIDs (e.g. job-position scoped). "
        "When omitted all accessible agents are considered.",
    )
    origin: Optional[str] = Field(
        None,
        description="Caller context: 'deep_agent' or 'free_planning'. "
        "Controls the workflow_name used in observability.",
    )


class DeepAgentPlanStep(BaseModel):
    """One step in a deep-agent execution plan."""

    step_number: int = Field(..., description="1-based step ordinal")
    agent_id: str = Field(..., description="UUID of the standalone agent to invoke")
    agent_name: str = Field(..., description="Human-readable agent name")
    description: str = Field(
        ...,
        description="What this step does",
        examples=["Search the web for competitor information"],
    )
    expected_input: str = Field(
        "",
        description="Description of the input the agent will receive",
    )

    @field_validator("expected_input", mode="before")
    @classmethod
    def _coerce_expected_input(cls, v: Any) -> str:
        if isinstance(v, (dict, list)):
            return json.dumps(v, ensure_ascii=False)
        return v if v is not None else ""


class DeepAgentPlan(BaseModel):
    """Structured execution plan returned by the orchestrator."""

    reasoning: str = Field(
        "",
        description="Brief reasoning for why these steps were chosen",
    )
    steps: list[DeepAgentPlanStep] = Field(
        ...,
        description="Ordered list of agent invocations",
    )


# ── Execution request ──────────────────────────────────────────

class DeepAgentExecuteRequest(BaseModel):
    """Execute a previously approved plan."""

    plan: DeepAgentPlan = Field(
        ...,
        description="The approved plan to execute",
    )
    conversation_id: str = Field(
        ...,
        description="Conversation this execution belongs to",
    )
    original_intent: str = Field(
        "",
        description="The original user intent (passed to each agent)",
    )
    origin: Optional[str] = Field(
        None,
        description="Caller context: 'deep_agent' or 'free_planning'.",
    )


class DeepAgentResumeRequest(BaseModel):
    """Resume execution after a step requested clarification."""

    plan: DeepAgentPlan = Field(
        ...,
        description="The full plan being executed",
    )
    conversation_id: str = Field(
        ...,
        description="Conversation this execution belongs to",
    )
    original_intent: str = Field(
        "",
        description="The original user intent",
    )
    resume_from_step: int = Field(
        ...,
        ge=1,
        description="1-based step number to resume from",
    )
    user_answer: str = Field(
        ...,
        min_length=1,
        description="User's response to the clarification questions",
    )
    prior_context: str = Field(
        "",
        description="Accumulated context from previous steps",
    )
    origin: Optional[str] = Field(
        None,
        description="Caller context: 'deep_agent' or 'free_planning'.",
    )


# ── Queue-based run DTOs ───────────────────────────────────────

class StartDeepAgentRunRequest(BaseModel):
    """Enqueue a deep-agent plan execution on the worker."""

    plan: DeepAgentPlan = Field(
        ...,
        description="The approved plan to execute",
    )
    conversation_id: str = Field(
        ...,
        description="Conversation this execution belongs to",
    )
    original_intent: str = Field(
        "",
        description="The original user intent (passed to each agent)",
    )
    origin: Optional[str] = Field(
        None,
        description="Caller context: 'deep_agent' or 'free_planning'.",
    )


class ResumeDeepAgentRunRequest(BaseModel):
    """Enqueue a deep-agent plan resume on the worker."""

    plan: DeepAgentPlan = Field(
        ...,
        description="The full plan being executed",
    )
    conversation_id: str = Field(
        ...,
        description="Conversation this execution belongs to",
    )
    original_intent: str = Field(
        "",
        description="The original user intent",
    )
    resume_from_step: int = Field(
        ...,
        ge=1,
        description="1-based step number to resume from",
    )
    user_answer: str = Field(
        ...,
        min_length=1,
        description="User's response to the clarification questions",
    )
    prior_context: str = Field(
        "",
        description="Accumulated context from previous steps",
    )
    origin: Optional[str] = Field(
        None,
        description="Caller context: 'deep_agent' or 'free_planning'.",
    )


class StartDeepAgentRunResponse(BaseModel):
    """Acknowledgement that a deep-agent run has been queued."""

    run_id: str = Field(
        ...,
        description="Unique identifier for the queued run",
    )
    status: str = Field(
        "queued",
        description="Initial run status",
    )


class DeepAgentRunStatusResponse(BaseModel):
    """Current status of a queued / running deep-agent run."""

    run_id: str = Field(
        ...,
        description="Unique run identifier",
    )
    status: str = Field(
        ...,
        description="Current status: queued, running, done, paused, terminated, error",
    )
    last_event_id: Optional[str] = Field(
        None,
        description="ID of the most recent SSE event emitted by this run",
    )
    last_event: Optional[dict[str, Any]] = Field(
        None,
        description="Payload of the most recent SSE event",
    )


class DeepAgentTerminateResponse(BaseModel):
    """Result of requesting cancellation for a deep-agent run."""

    terminated: bool = Field(
        ...,
        description="True if the cancellation was requested successfully",
    )
    run_id: str = Field(
        ...,
        description="ID of the run",
    )
    message: str = Field(
        "",
        description="Human-readable status message",
    )
    outcome: StopOutcome = Field(..., description="How the stop ended")


# ── Conversation persistence DTOs ──────────────────────────────

class CreateDeepAgentConversationRequest(BaseModel):
    """Start a new deep-agent conversation."""

    title: str = Field(
        default="New Deep Agent Chat",
        max_length=255,
        description="Display title",
    )
    initial_query: Optional[str] = Field(
        default=None,
        max_length=120,
        description="Preview of the first user message (truncated to 120 chars).",
    )


class UpdateDeepAgentConversationRequest(BaseModel):
    """Update a deep-agent conversation."""

    title: Optional[str] = Field(None, max_length=255)
    status: Optional[str] = Field(None)


class SaveDeepAgentMessageRequest(BaseModel):
    """Persist a message in a deep-agent conversation."""

    role: str = Field(..., description="user | assistant | system")
    content: str = Field(..., min_length=1)
    message_type: str = Field(
        default="message",
        description="message | plan | plan_feedback | step_result | execution_done",
    )
    metadata: Optional[dict[str, Any]] = Field(None)


class DeepAgentMessageResponse(BaseModel):
    """Single persisted message."""

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    message_type: str = "message"
    metadata: Optional[dict[str, Any]] = None
    created_at: Optional[datetime] = None


class DeepAgentConversationResponse(BaseModel):
    """Full conversation with messages."""

    id: uuid.UUID
    user_id: Optional[str] = None
    title: str
    status: str = "planning"
    created_at: Optional[datetime] = None
    messages: list[DeepAgentMessageResponse] = Field(default_factory=list)


class DeepAgentConversationListResponse(BaseModel):
    """Paginated list of deep-agent conversations."""

    conversations: list[DeepAgentConversationResponse]
    total: int
