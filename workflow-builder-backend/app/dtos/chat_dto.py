"""Request/Response DTOs for the chat routing endpoints."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field

from app.dtos.attachment_dto import AttachmentPayload
from app.dtos.turn_dto import TurnRequest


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


class ChatRoutingContext(BaseModel):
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


class ChatRouteStartRequest(TurnRequest):
    """Request body for POST /chat/route/start — let the server find the workflow for a message."""

    conversation_id: uuid.UUID = Field(..., description="The caller's chat conversation that keeps the message and what comes of it")
    message_id: Optional[uuid.UUID] = Field(
        None, description="The message whose proposed workflow was refused: it is looked for again, with routing_context",
    )
    message: str = Field(
        ...,
        description="User chat message to match against workflows",
        examples=["Process this invoice"],
    )
    attachments: list[AttachmentPayload] = Field(
        default_factory=list, description="Files of the message. Without any, those of message_id are used",
    )
    llm_config_id: Optional[str] = Field(
        None,
        description="LLM config to use for routing decisions",
    )
    job_position_id: Optional[str] = Field(
        None,
        description="Scope routing to workflows allocated to this job position. The matching one is then run at once",
        examples=["pos_recruiter_01"],
    )
    routing_context: Optional[ChatRoutingContext] = Field(
        None,
        description="Prior suggestion and clarification for follow-up routing",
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
