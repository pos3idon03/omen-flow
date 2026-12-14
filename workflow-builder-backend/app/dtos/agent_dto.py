"""Request/Response DTOs for standalone agent endpoints."""

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.dtos.answer_dto import AnswerRequest
from app.dtos.attachment_dto import AttachmentPayload


class CreateAgentRequest(BaseModel):
    """Create a new standalone agent."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Human-readable agent name",
        examples=["Email Assistant", "Code Reviewer"],
    )
    description: str = Field(
        "",
        description="Short summary of what the agent does",
        examples=["Researches a topic on the web and summarises the findings"],
    )
    config: dict[str, Any] = Field(
        default_factory=dict,
        description="Agent configuration (llm_config, prompt, skills, execution_mode, etc.)",
    )
    department_id: Optional[str] = Field(
        None,
        description="UUID of the department this agent belongs to",
        examples=["b1e2d3c4-5678-9abc-def0-1234567890ab"],
    )


class UpdateAgentRequest(BaseModel):
    """Partial update for an existing agent. Only supplied fields are changed."""

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="New agent name",
        examples=["Email Assistant v2"],
    )
    description: Optional[str] = Field(
        None,
        description="Updated description",
    )
    config: Optional[dict[str, Any]] = Field(
        None,
        description="Replacement agent configuration object (llm_config, prompt, skills, execution_mode, etc.)",
    )
    department_id: Optional[str] = Field(
        None,
        description="UUID of the department to reassign this agent to",
        examples=["b1e2d3c4-5678-9abc-def0-1234567890ab"],
    )


class AgentResponse(BaseModel):
    """Full agent record returned by read endpoints."""

    id: uuid.UUID = Field(
        ...,
        description="Unique agent identifier",
        examples=["a1b2c3d4-5678-9abc-def0-1234567890ab"],
    )
    name: str = Field(..., description="Agent name")
    description: str = Field(..., description="Agent description")
    config: dict[str, Any] = Field(
        ...,
        description="Agent configuration object (llm_config, prompt, skills, execution_mode, etc.)",
    )
    department_id: Optional[str] = Field(
        None,
        description="UUID of the owning department, if any",
    )
    created_at: Optional[datetime] = Field(None, description="Creation timestamp (UTC)")
    updated_at: Optional[datetime] = Field(None, description="Last-update timestamp (UTC)")


class AgentListResponse(BaseModel):
    """Paginated list of agents."""

    agents: list[AgentResponse] = Field(..., description="List of agent records")
    total: int = Field(..., description="Total number of agents matching the query")


MAX_ATTACHMENTS = 10  # each can be a PDF with many pages that a model reads


class AgentChatRequest(AnswerRequest):
    """Send a message to an agent's chat thread."""

    message: str = Field(
        ...,
        description="User message to send to the agent",
        examples=["Summarise yesterday's unread emails"],
    )
    thread_id: Optional[str] = Field(
        None,
        description="Chat thread ID. Auto-generated if omitted.",
        examples=["thrd_abc123"],
    )
    attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        description=f"File attachments to include with the message, at most {MAX_ATTACHMENTS}",
    )

    @field_validator("attachments")
    @classmethod
    def _not_too_many(cls, attachments: list[AttachmentPayload]) -> list[AttachmentPayload]:
        if len(attachments) > MAX_ATTACHMENTS:
            # The text of a ValueError would not reach the user.
            raise PydanticCustomError(
                "too_many_attachments",
                "You can attach at most {most} files to one message. {count} are attached.",
                {"most": MAX_ATTACHMENTS, "count": len(attachments)},
            )
        return attachments


class AgentResumeRequest(AnswerRequest):
    """Resume an agent paused at a guard checkpoint."""

    decision: str = Field(
        ...,
        description="Guard resolution: 'approved' or 'rejected'.",
        examples=["approved"],
    )
    feedback: Optional[str] = Field(
        None,
        description="Optional feedback when rejecting a guard.",
        examples=["The draft contains confidential data, please redact."],
    )


class AgentChatMessage(BaseModel):
    """Single message within an agent chat thread."""

    id: uuid.UUID = Field(..., description="Message identifier")
    role: str = Field(
        ...,
        description="Message author role: 'user', 'assistant', or 'tool'",
        examples=["user", "assistant"],
    )
    content: str = Field(..., description="Message body text")
    tool_calls: list[Any] = Field(
        default_factory=list,
        description="Tool invocations made by the assistant in this turn",
    )
    attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        description="File attachments included with the message",
    )
    created_at: Optional[datetime] = Field(None, description="Message timestamp (UTC)")


class AgentChatHistoryResponse(BaseModel):
    """Full chat history for a single agent thread."""

    thread_id: str = Field(
        ...,
        description="Thread identifier",
        examples=["thrd_abc123"],
    )
    messages: list[AgentChatMessage] = Field(..., description="Ordered list of messages in the thread")


class AgentThreadSummary(BaseModel):
    """Lightweight summary of an agent chat thread."""

    thread_id: str = Field(
        ...,
        description="Thread identifier",
        examples=["thrd_abc123"],
    )
    last_message: str = Field(..., description="Preview of the most recent message")
    last_role: str = Field(
        ...,
        description="Role of the most recent message author: 'user' or 'assistant'",
        examples=["assistant"],
    )
    last_at: Optional[datetime] = Field(None, description="Timestamp of the most recent message (UTC)")


class AgentThreadListResponse(BaseModel):
    """List of chat threads for an agent."""

    threads: list[AgentThreadSummary] = Field(..., description="Thread summaries")


class AgentPlannerMessage(BaseModel):
    """Single message in the agent-planner conversation."""

    role: str = Field(
        ...,
        description="Message role: user or assistant",
        examples=["user"],
    )
    content: str = Field(
        ...,
        description="Message content",
        examples=["I want an agent that monitors Slack and summarises threads."],
    )


class AgentPlannerRequest(BaseModel):
    """Kick off or continue an agent-planner conversation."""

    intent: str = Field(
        ...,
        min_length=1,
        description="User intent for creating an agent",
        examples=["Build an agent that triages GitHub issues"],
    )
    conversation_history: list[AgentPlannerMessage] = Field(
        default_factory=list,
        description="Prior messages in this planner conversation for multi-turn context",
    )
    include_tool_recommendations: bool = Field(
        default=True,
        description="When True, uses the enhanced two-phase planner with tool recommendations",
    )
    skip_tool_selection: bool = Field(
        default=False,
        description=(
            "When True with include_tool_recommendations, runs analysis and synthesis "
            "in one stream (legacy one-shot). Ignored when planner_analysis is set."
        ),
    )
    planner_analysis: Optional[dict[str, Any]] = Field(
        None,
        description=(
            "Echo of the analysis JSON from a prior awaiting_tool_selection event; "
            "when set, only synthesis runs using selected_tool_names."
        ),
    )
    selected_tool_names: Optional[list[str]] = Field(
        None,
        description=(
            "MCP tool display names chosen by the user; required with planner_analysis "
            "(empty list means no tools). Ignored on the first planner leg."
        ),
    )


# ── Planner conversation persistence DTOs ─────────────────────────


class CreatePlannerConversationRequest(BaseModel):
    """Start a new planner conversation."""

    title: str = Field(
        default="New Planner Chat",
        max_length=255,
        description="Display title for the planner conversation",
        examples=["Email Agent Planning"],
    )


class UpdatePlannerConversationRequest(BaseModel):
    """Rename a planner conversation."""

    title: Optional[str] = Field(
        None,
        max_length=255,
        description="New title for the conversation",
        examples=["Email Agent Planning (v2)"],
    )


class SavePlannerMessageRequest(BaseModel):
    """Append a message to a planner conversation."""

    role: str = Field(
        ...,
        description="Message role: 'user' or 'assistant'",
        examples=["user"],
    )
    content: str = Field(
        ...,
        min_length=1,
        description="Message body text",
    )
    message_type: str = Field(
        default="message",
        description="Message sub-type: 'message' or 'agent_config'",
        examples=["message", "agent_config"],
    )
    metadata: Optional[dict[str, Any]] = Field(
        None,
        description="Arbitrary key-value metadata attached to the message (e.g. generated agent config)",
    )


class PlannerMessageResponse(BaseModel):
    """Persisted planner message."""

    id: uuid.UUID = Field(..., description="Message identifier")
    conversation_id: uuid.UUID = Field(..., description="Parent conversation identifier")
    role: str = Field(
        ...,
        description="Message role: 'user' or 'assistant'",
        examples=["assistant"],
    )
    content: str = Field(..., description="Message body text")
    message_type: str = Field(
        default="message",
        description="Message sub-type: 'message' or 'agent_config'",
    )
    metadata: Optional[dict[str, Any]] = Field(
        None,
        description="Arbitrary key-value metadata attached to the message",
    )
    created_at: Optional[datetime] = Field(None, description="Message timestamp (UTC)")


class PlannerConversationResponse(BaseModel):
    """Full planner conversation with its messages."""

    id: uuid.UUID = Field(..., description="Conversation identifier")
    user_id: Optional[str] = Field(None, description="Owner user ID")
    title: str = Field(..., description="Conversation display title")
    created_at: Optional[datetime] = Field(None, description="Creation timestamp (UTC)")
    messages: list[PlannerMessageResponse] = Field(
        default_factory=list,
        description="Messages in chronological order",
    )


class PlannerConversationListResponse(BaseModel):
    """Paginated list of planner conversations."""

    conversations: list[PlannerConversationResponse] = Field(
        ..., description="Planner conversation records",
    )
    total: int = Field(..., description="Total number of planner conversations")
