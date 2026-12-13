"""Request/Response DTOs for the chat routing endpoints."""

from typing import Any, Optional

from pydantic import BaseModel, Field

from app.dtos.answer_dto import AnswerRequest
from app.dtos.attachment_dto import AttachmentPayload


class ConversationHistoryEntry(BaseModel):
    """A single message in a multi-turn conversation context."""

    role: str = Field(
        ...,
        description="Message author role. Allowed values: 'user', 'assistant'",
        examples=["user", "assistant"],
    )
    content: str = Field(
        ...,
        description="Plain-text or markdown message body",
        examples=["What is our refund policy?"],
    )


class ChatRouteRequest(AnswerRequest):
    """Request body for POST /chat/route — auto-route a message to the best workflow."""

    message: str = Field(
        ...,
        description="User chat message",
        examples=["I need help with my order"],
    )
    llm_config_id: Optional[str] = Field(
        None,
        description="LLM config to use for routing decisions",
        examples=["cfg_gpt4o"],
    )
    thread_id: Optional[str] = Field(
        None,
        description="Thread ID for conversation continuity; auto-generated if omitted",
        examples=["thr_abc123"],
    )
    attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        description="Processed attachment metadata from the upload endpoint",
    )
    attachment_summaries: Optional[str] = Field(
        None,
        description="User description of attachment content (required when attachments are present)",
        examples=["A PDF invoice from January 2025"],
    )
    conversation_history: list[ConversationHistoryEntry] = Field(
        default_factory=list,
        description="Previous messages for multi-turn context; each entry has role + content",
    )


class ChatWorkflowSummary(BaseModel):
    """Lightweight workflow info returned by GET /chat/workflows."""

    id: str = Field(
        ...,
        description="Workflow unique identifier",
        examples=["a1b2c3d4-e5f6-7890-abcd-ef1234567890"],
    )
    name: str = Field(
        ...,
        description="Workflow display name",
        examples=["Customer Support Bot"],
    )
    description: str = Field(
        ...,
        description="Short summary of the workflow's purpose",
        examples=["Handles tier-1 support tickets"],
    )


class ChatRouteMatchRoutingContext(BaseModel):
    """Optional follow-up context when re-running match after reject or clarify."""

    prior_suggested_workflow_id: Optional[str] = Field(
        None,
        description="ID of the workflow previously suggested to the user",
        examples=["a1b2c3d4-e5f6-7890-abcd-ef1234567890"],
    )
    prior_suggested_workflow_name: Optional[str] = Field(
        None,
        description="Name of the workflow previously suggested",
        examples=["Invoice Processor"],
    )
    rejection_reason: Optional[str] = Field(
        None,
        description="Why the user rejected the previous suggestion",
        examples=["I need a different department"],
    )
    clarification_notes: Optional[str] = Field(
        None,
        description="Additional context the user provided after being asked to clarify",
        examples=["I meant the B2B invoice flow, not the consumer one"],
    )


class ChatRouteMatchRequest(BaseModel):
    """Request body for POST /chat/route/match — find the best workflow without executing."""

    message: str = Field(
        ...,
        description="User chat message to match against workflows",
        examples=["Process this invoice"],
    )
    llm_config_id: Optional[str] = Field(
        None,
        description="LLM config to use for routing decisions",
    )
    document_context: Optional[str] = Field(
        None,
        description="Optional document / attachment summary (legacy; prefer attachment_summaries)",
    )
    attachment_summaries: Optional[str] = Field(
        None,
        description="User description of attachment content for routing",
    )
    routing_context: Optional[ChatRouteMatchRoutingContext] = Field(
        None,
        description="Prior suggestion and clarification for follow-up routing",
    )
    conversation_history: list[ConversationHistoryEntry] = Field(
        default_factory=list,
        description="Previous messages for multi-turn context",
    )
    job_position_id: Optional[str] = Field(
        None,
        description="Scope routing to workflows allocated to this job position",
        examples=["pos_recruiter_01"],
    )


class WorkflowMatch(BaseModel):
    """A single workflow match returned by the route-match endpoint."""

    id: str = Field(
        ...,
        description="Matched workflow unique identifier",
        examples=["a1b2c3d4-e5f6-7890-abcd-ef1234567890"],
    )
    name: str = Field(
        ...,
        description="Workflow display name",
        examples=["Invoice Processor"],
    )
    description: str = Field(
        ...,
        description="Short summary of what the workflow does",
        examples=["Extracts line items from PDF invoices"],
    )


class ChatRouteMatchResponse(BaseModel):
    """Response for POST /chat/route/match."""

    matched_workflow: Optional[WorkflowMatch] = Field(
        None, description="Best-matching workflow, or null if none found"
    )
    alternatives: list[WorkflowMatch] = Field(
        default_factory=list,
        description="Up to 3 next-best alternative workflows",
    )
    available_workflows: list[WorkflowMatch] = Field(
        default_factory=list,
        description="All chat-trigger workflows available to the user",
    )


class GenerateTitleRequest(BaseModel):
    """Request body for POST /chat/generate-title."""

    query: str = Field(
        ...,
        description="The user's chat message used to derive the title",
        examples=["Schedule an interview with the candidate for next week"],
    )
    job_position_id: Optional[str] = Field(
        None,
        description="Job position ID; its name is resolved server-side for context",
        examples=["pos_recruiter_01"],
    )
    workflow_id: Optional[str] = Field(
        None,
        description="Workflow ID; its name is resolved server-side for context",
        examples=["a1b2c3d4-e5f6-7890-abcd-ef1234567890"],
    )


class GenerateTitleResponse(BaseModel):
    """Response for POST /chat/generate-title."""

    title: str = Field(
        ...,
        description="LLM-generated chat title (max 5 words)",
        examples=["Schedule Candidate Interview"],
    )
