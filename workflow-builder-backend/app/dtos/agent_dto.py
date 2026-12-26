"""Request/Response DTOs for standalone agent endpoints."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, Field, StringConstraints, field_validator
from pydantic_core import PydanticCustomError

from app.dtos.attachment_dto import AttachmentPayload
from app.dtos.turn_dto import TurnRequest


DraftState = Literal["draft", "waiting", "sent_back"]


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
    needs_approval: bool = Field(False, description="Whether a saved change stays a draft until another person approves it")
    draft_state: Optional[DraftState] = Field(None, description="Of the saved change that no run uses yet. Null without one")


class SimilarAgentsRequest(BaseModel):
    text: str = Field(
        ..., min_length=1, max_length=4000, description="What the new agent should do",
        examples=["Invoice checker: compares invoices with their orders"],
    )


class SimilarAgent(BaseModel):
    id: str
    name: str
    description: str
    reason: Optional[str] = Field(None, description="What it already does of the wish. Null when only words were compared")


class SimilarAgentsResponse(BaseModel):
    agents: list[SimilarAgent] = Field(description="The best match first. Empty when no agent does this yet")


class AgentApprovalRequest(BaseModel):
    needs_approval: bool


class DraftRequest(BaseModel):
    revision: str = Field(..., description="Of the draft that the person has seen. Another one is refused with 409")


class AskForApprovalRequest(BaseModel):
    note: str = Field("", max_length=2000, description="What changed, for whoever approves it")


class SendBackRequest(DraftRequest):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)] = Field(
        ..., description="What should be changed first",
    )


class AgentDraftResponse(BaseModel):
    """A saved change of an agent that no run uses yet."""

    name: str
    description: str
    config: dict[str, Any]
    revision: str
    state: DraftState
    changed_by: Optional[str] = Field(None, description="Who changed it last")
    changed_at: datetime
    note: str = Field("", description="Of who asked for approval, or sent it back")
    note_by: Optional[str] = None
    diff: str = Field(..., description="Unified diff from what runs use to the draft, without keys")
    keys_changed: bool = Field(..., description="Whether it has other keys, which the diff does not show")
    not_publishable: Optional[str] = Field(None, description="Why the caller may not publish it. Null when they may")


class AgentListResponse(BaseModel):
    """Paginated list of agents."""

    agents: list[AgentResponse] = Field(..., description="List of agent records")
    total: int = Field(..., description="Total number of agents matching the query")


MAX_ATTACHMENTS = 10  # each can be a PDF with many pages that a model reads


class AgentChatRequest(TurnRequest):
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
    with_draft: bool = Field(False, description="A new thread tests the draft of the agent. Only for builders")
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


class AgentResumeRequest(TurnRequest):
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
    running_run_id: Optional[str] = Field(
        None, description="The run that is queued or at work on the thread. Null when there is none, or nobody can tell",
    )
    open_question: Optional[dict[str, Any]] = Field(
        None, description="The question that the thread waits with, as the interrupt event had it. Null while a run is at work",
    )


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
    running_run_id: Optional[str] = Field(
        None, description="The run that is queued or at work on the thread. Null when there is none, or nobody can tell",
    )


class AgentThreadListResponse(BaseModel):
    """List of chat threads for an agent."""

    threads: list[AgentThreadSummary] = Field(..., description="Thread summaries")


class AgentPlannerRequest(BaseModel):
    """Kick off or continue an agent-planner conversation."""

    intent: str = Field(
        ...,
        min_length=1,
        description="User intent for creating an agent",
        examples=["Build an agent that triages GitHub issues"],
    )
    conversation_id: Optional[str] = Field(
        None,
        description="The planner conversation that keeps the request and what comes of it. Without it one is made",
    )
    request_id: Optional[uuid.UUID] = Field(
        None,
        description="Made by the client for one press. A second request with it starts nothing and gets the first answer",
    )
    include_tool_recommendations: bool = Field(
        default=True,
        description="When True, uses the enhanced two-phase planner with tool recommendations",
    )

    selected_tool_names: Optional[list[str]] = Field(
        None,
        description=(
            "The tools that the person chose for the open tool_selection of the conversation; empty means none. "
            "Only the prompt is written then, and the intent is not saved as a new message."
        ),
    )


class WorkflowPlannerRequest(BaseModel):
    """Begin or go on with a conversation with the workflow planner."""

    intent: str = Field(
        ..., min_length=1, max_length=20_000, description="What the person wrote",
        examples=["Turn a list of open invoices into reminders, and let Finance approve the final notices"],
    )
    conversation_id: Optional[str] = Field(None, description="The conversation that it belongs to. Without it one is made")
    workflow_id: Optional[uuid.UUID] = Field(
        None,
        description="The saved workflow that a new conversation is about: it then proposes changes, and none is made. "
        "An existing conversation keeps its own: leave it out, or send the same",
    )
    request_id: Optional[uuid.UUID] = Field(
        None,
        description="Made by the client for one press. A second request with it starts nothing and gets the first answer",
    )


class StartAgentPlannerResponse(BaseModel):
    """A queued run of the agent planner or the workflow planner. Its events come on ``/runs/{run_id}/events``."""

    run_id: str = Field(..., description="The queued run")
    conversation_id: str = Field(..., description="The conversation that keeps it, also when the server has made it")
    status: str = Field("queued", description="Always 'queued'")


class PlannerToolSelection(BaseModel):
    """The choice of tools that waits for the person: the fields of the ``awaiting_tool_selection`` event."""

    message: str
    planner_analysis: dict[str, Any] = Field(default_factory=dict)
    recommended_tools: list[Any] = Field(default_factory=list)
    recommended_artifacts: Optional[list[dict[str, str]]] = Field(None, description="Those that are here, each with id, name, category and reason")
    analysis: Optional[dict[str, Any]] = None


# ── Planner conversation persistence DTOs ─────────────────────────


class UpdatePlannerConversationRequest(BaseModel):
    """Rename a planner conversation."""

    title: Optional[str] = Field(
        None,
        max_length=255,
        description="New title for the conversation",
        examples=["Email Agent Planning (v2)"],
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
        description="Message sub-type: 'message', 'agent_config', 'error', or 'proposal' of the workflow planner",
    )
    metadata: Optional[dict[str, Any]] = Field(
        None,
        description="Arbitrary key-value metadata attached to the message",
    )
    created_at: Optional[datetime] = Field(None, description="Message timestamp (UTC)")


class _ConversationWithPlanner(BaseModel):
    """What the conversations of both planners have. ``messages`` is empty in the list of conversations."""

    id: uuid.UUID = Field(..., description="Conversation identifier")
    user_id: Optional[str] = Field(None, description="Owner user ID")
    title: str = Field(..., description="Conversation display title")
    created_at: Optional[datetime] = Field(None, description="Creation timestamp (UTC)")
    running_run_id: Optional[str] = Field(None, description="The run that is queued or at work for it")
    messages: list[PlannerMessageResponse] = Field(
        default_factory=list,
        description="Messages in chronological order",
    )


class WorkflowPlannerConversationResponse(_ConversationWithPlanner):
    """Conversation with the workflow planner."""

    workflow_id: Optional[uuid.UUID] = Field(None, description="The saved workflow that it is about. Null: about a new one")


class WorkflowFingerprintResponse(BaseModel):
    """How a workflow is saved now, to compare with the ``base`` of proposed changes."""

    fingerprint: str = Field(..., description="Another one after every saved change. Moving a step on the canvas is none")


class ChangedCopyRequest(BaseModel):
    """Make a new workflow with the changes that a message proposes."""

    name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]] = Field(
        None, description="Of the new workflow. Without it: the name of the original with (changed). A number is added when it is taken",
    )


class ChangedCopyResponse(BaseModel):
    """The new workflow. The original is as it was."""

    workflow_id: uuid.UUID
    name: str
    notes: list[str] = Field(..., description="What a person still has to set up in it")


class PlannerConversationResponse(_ConversationWithPlanner):
    """Full conversation with the agent planner."""

    tool_selection: Optional[PlannerToolSelection] = Field(
        None, description="The choice of tools, while it is open. Not in the list of conversations",
    )


class WorkflowPlannerConversationListResponse(BaseModel):
    """Paginated list of conversations with the workflow planner."""

    conversations: list[WorkflowPlannerConversationResponse] = Field(..., description="Conversation records")
    total: int = Field(..., description="Number of conversations on this page")


class PlannerConversationListResponse(BaseModel):
    """Paginated list of planner conversations."""

    conversations: list[PlannerConversationResponse] = Field(
        ..., description="Planner conversation records",
    )
    total: int = Field(..., description="Total number of planner conversations")
