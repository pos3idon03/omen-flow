"""Request/Response DTOs for the deep-agent orchestrator endpoints."""

import json
import uuid
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.dtos.agent_dto import MAX_ATTACHMENTS
from app.dtos.attachment_dto import AttachmentPayload
from app.dtos.execution_dto import StopOutcome


# By these the server decides what waits for an approval or an answer, and what belongs to a run.
_SERVER_KEYS = {"step", "run_id", "for_run", "taken_by", "taken_at", "saves_approval"}
_REQUEST_ID = "Made by the client for one press. A second request with it starts nothing and gets the first answer"
# Far more than any model reads, so nobody is refused who could be answered. The context holds the request and the answers
# whole, and about 100,000 characters of results (``deep_agent_orchestrator._within_limit``).
_MOST_TEXT = 1_000_000
_MOST_CONTEXT = 5_000_000
_RUNNING = "The run that is queued or at work for this conversation, a planning or a plan. Null also while it waits for a person"


# ── Plan request / response ────────────────────────────────────

class DeepAgentPlanRequest(BaseModel):
    """Kick off or refine a deep-agent plan."""

    intent: str = Field(
        ...,
        min_length=1,
        description="What the person wrote now. It is saved as their message",
        examples=["Research competitors and draft a summary email"],
    )
    conversation_id: str = Field(
        ...,
        description="The conversation that keeps the request and what comes of it. The planner reads what was said there",
    )
    message_type: Literal["message", "plan_feedback"] = Field(
        "message",
        description="'plan_feedback' when the person wants the plan that is shown to be changed",
    )
    request_id: Optional[uuid.UUID] = Field(None, description=_REQUEST_ID)
    chat_conversation_id: Optional[uuid.UUID] = Field(
        None,
        description="The caller's chat conversation in which this was written. The server adds the message there, with its plan",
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
    attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        max_length=MAX_ATTACHMENTS,
        description="Files of this message, as uploaded. The server reads them once and gives them to every step of the "
        "conversation's plans, also those of later requests.",
    )


class DeepAgentStepTool(BaseModel):
    """An extra tool that a step gives its agent."""

    id: str = Field(..., description="UUID of the tool. Only this counts")
    name: str = Field("", description="Tool name, for display only", examples=["PowerPoint"])


class DeepAgentStepSkill(BaseModel):
    """An extra skill that a step gives its agent."""

    id: str = Field(..., description="UUID of the skill. Only this counts")
    name: str = Field("", description="Skill name, for display only", examples=["polite-mail"])


class DeepAgentPlanStep(BaseModel):
    """One step in a deep-agent execution plan.

    Plans that wait for the user are found by what is in their steps (``waiting_steps._pause_id``). A new
    field must have a default: with that value it does not count there, so older plans are still found.
    """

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
    tools: list[DeepAgentStepTool] = Field(
        default_factory=list,
        description="Extra tools for this step only, without those that the agent has already",
    )
    skills: list[DeepAgentStepSkill] = Field(
        default_factory=list,
        description="Extra skills for this step only, without those that the agent has already",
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
        max_length=_MOST_TEXT,
        description="The original user intent (passed to each agent)",
    )
    origin: Optional[str] = Field(
        None,
        description="Caller context: 'deep_agent' or 'free_planning'.",
    )
    request_id: Optional[uuid.UUID] = Field(None, description=_REQUEST_ID)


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
        max_length=_MOST_TEXT,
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
        max_length=_MOST_TEXT,
        description="User's response to the clarification questions",
    )
    asked_by: Optional[str] = Field(
        None,
        description="The run that asked the question which the person saw. An answer to another one is refused",
    )
    prior_context: str = Field(
        "",
        max_length=_MOST_CONTEXT,
        description="Accumulated context from previous steps",
    )
    origin: Optional[str] = Field(
        None,
        description="Caller context: 'deep_agent' or 'free_planning'.",
    )
    request_id: Optional[uuid.UUID] = Field(None, description=_REQUEST_ID)


class StartDeepAgentRunResponse(BaseModel):
    """Acknowledgement that a deep-agent run has been queued."""

    run_id: str = Field(
        ...,
        description="Unique identifier for the queued run",
    )
    conversation_id: str = Field(..., description="The conversation that keeps it")
    message_id: Optional[str] = Field(None, description="The message in the chat of chat_conversation_id. Null without one")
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
        description="message | plan_feedback | step_result | execution_done. Plans are written by the server only",
    )
    metadata: Optional[dict[str, Any]] = Field(None, description="Not what the server goes by: see _SERVER_KEYS")

    @field_validator("message_type")
    @classmethod
    def _is_no_plan(cls, value: str) -> str:
        if value == "plan":
            raise ValueError("Only the server writes this")
        return value

    @field_validator("metadata")
    @classmethod
    def _has_no_server_keys(cls, value: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        if value and (_SERVER_KEYS & set(value) or value.get("type") in ("run_id", "plan_approved")):
            raise ValueError("Only the server writes this")
        return value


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
    running_run_id: Optional[str] = Field(None, description=_RUNNING)
    messages: list[DeepAgentMessageResponse] = Field(default_factory=list)


class DeepAgentConversationListResponse(BaseModel):
    """Paginated list of deep-agent conversations."""

    conversations: list[DeepAgentConversationResponse]
    total: int
