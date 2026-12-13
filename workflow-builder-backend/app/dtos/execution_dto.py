"""Request/Response DTOs for workflow execution endpoints."""

import uuid
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.dtos.answer_dto import AnswerRequest
from app.dtos.attachment_dto import AttachmentPayload


class CompileWorkflowResponse(BaseModel):
    """Result of compiling a workflow into an executable graph."""

    workflow_id: uuid.UUID = Field(..., description="ID of the compiled workflow")
    status: str = Field(
        "compiled",
        description="Compilation outcome. Allowed values: 'compiled', 'error'",
        examples=["compiled"],
    )
    node_count: int = Field(..., description="Number of nodes in the compiled graph", examples=[7])
    edge_count: int = Field(..., description="Number of edges in the compiled graph", examples=[6])


class ExecuteWorkflowRequest(AnswerRequest):
    """Synchronously execute a compiled workflow."""

    message: str = Field(
        ...,
        description="User input message to the workflow",
        examples=["What is our refund policy?"],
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


class ExecuteWorkflowResponse(BaseModel):
    """Result of a synchronous workflow execution."""

    thread_id: str = Field(
        ...,
        description="Thread ID used for this execution (may be auto-generated)",
        examples=["thr_abc123"],
    )
    workflow_id: uuid.UUID = Field(..., description="ID of the executed workflow")
    response: str = Field(
        ...,
        description="Final natural-language response produced by the workflow",
    )
    node_outputs: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Per-node outputs in execution order. Each dict contains 'node_id', 'node_name', and 'output'",
    )
    steps_executed: int = Field(
        0,
        description="Total number of graph steps that ran during execution",
        examples=[4],
    )
    interrupted: bool = Field(
        False,
        description="True if the workflow paused at a human-in-the-loop node",
    )
    interrupt_prompt: Optional[str] = Field(
        None,
        description="Question or instruction shown to the user when interrupted",
    )
    interrupt_node: Optional[str] = Field(
        None,
        description="Name of the node that triggered the interrupt",
    )


class ResumeWorkflowRequest(AnswerRequest):
    """Resume a workflow that was interrupted at a human-in-the-loop node."""

    workflow_id: str = Field(
        ...,
        description="ID of the workflow to resume",
        examples=["a1b2c3d4-e5f6-7890-abcd-ef1234567890"],
    )
    input: str = Field(
        ...,
        description="Human response to the interrupt prompt",
        examples=["Yes, approve the refund"],
    )
    attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        description="Processed attachment metadata from the upload endpoint",
    )


class PendingInterruptRecord(BaseModel):
    """Internal model representing a persisted pending interrupt."""

    id: str = Field(..., description="Unique interrupt record ID")
    channel_id: str = Field(..., description="Channel where the interrupt was raised (e.g. Slack channel ID)")
    channel_type: str = Field(
        ...,
        description="Channel type. Allowed values: 'slack', 'teams', 'web', 'email'",
        examples=["slack", "web"],
    )
    workflow_id: str = Field(..., description="Workflow that is paused")
    thread_id: str = Field(..., description="Conversation thread that is paused")
    interrupt_prompt: str = Field("", description="Prompt shown to the user for approval / input")
    interrupt_node: str = Field("", description="Name of the node that triggered the interrupt")
    sender_key: str = Field("", description="Identifier of the user who triggered the workflow")
    event_payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Original event payload that initiated the run (channel-specific shape)",
    )
    resolved: bool = Field(False, description="True once the interrupt has been answered")


class ThreadHistoryResponse(BaseModel):
    """Conversation history for a single thread."""

    thread_id: str = Field(..., description="Thread identifier", examples=["thr_abc123"])
    messages: list[dict[str, Any]] = Field(
        ...,
        description="What the person wrote and the replies to it, in order. Each has 'role' (user|assistant) and 'content'",
    )
    response: str = Field(
        ...,
        description="The last reply. Empty when there is none yet",
    )


# The names of ``stop.Outcome`` in lower case: the screens compare these, not the messages.
StopOutcome = Literal["ended", "not_yet", "not_begun", "over", "nothing", "unknown", "failed"]


class TerminateResponse(BaseModel):
    """Result of forcibly terminating a running workflow thread."""

    terminated: bool = Field(..., description="True if the thread was successfully terminated")
    thread_id: str = Field(..., description="ID of the terminated thread")
    message: str = Field("", description="Human-readable status message")
    outcome: StopOutcome = Field(..., description="How the stop ended")


# ---------------------------------------------------------------------------
# Queue-based run endpoints
# ---------------------------------------------------------------------------


class StartRunRequest(AnswerRequest):
    """Enqueue a new workflow run for asynchronous execution."""

    workflow_id: str = Field(
        ...,
        description="ID of the workflow to execute",
        examples=["a1b2c3d4-e5f6-7890-abcd-ef1234567890"],
    )
    message: str = Field(
        ...,
        description="User input message",
        examples=["Analyse the Q3 report"],
    )
    thread_id: Optional[str] = Field(
        None,
        description="Thread ID for conversation continuity; auto-generated if omitted",
    )
    attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        description="Processed attachment metadata from the upload endpoint",
    )
    job_position_id: Optional[str] = Field(
        None,
        description="Job position context for validation",
        examples=["pos_recruiter_01"],
    )


class StartRunResponse(BaseModel):
    """Acknowledgement that a run has been queued."""

    run_id: str = Field(
        ...,
        description="Unique identifier for the queued run",
        examples=["run_xyz789"],
    )
    thread_id: str = Field(
        ...,
        description="Thread ID assigned to this run",
        examples=["thr_abc123"],
    )
    status: str = Field(
        "queued",
        description="Initial run status. Always 'queued' on creation",
        examples=["queued"],
    )


class ResumeRunRequest(AnswerRequest):
    """Resume an interrupted queue-based run with a human response."""

    workflow_id: str = Field(
        ...,
        description="ID of the workflow to resume",
        examples=["a1b2c3d4-e5f6-7890-abcd-ef1234567890"],
    )
    thread_id: str = Field(
        ...,
        description="Thread to resume",
        examples=["thr_abc123"],
    )
    input: str = Field(
        ...,
        description="Human response to the interrupt prompt",
        examples=["Approve"],
    )
    attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        description="Processed attachment metadata from the upload endpoint",
    )


class RunStatusResponse(BaseModel):
    """Current status of a queued / running workflow run."""

    run_id: str = Field(
        ...,
        description="Unique run identifier",
        examples=["run_xyz789"],
    )
    status: str = Field(
        ...,
        description="Current status. Allowed values: 'queued', 'running', 'completed', 'failed', 'interrupted'",
        examples=["running"],
    )
    last_event_id: Optional[str] = Field(
        None,
        description="ID of the most recent SSE event emitted by this run",
    )
    last_event: Optional[dict[str, Any]] = Field(
        None,
        description="Payload of the most recent SSE event. Shape varies by event type",
    )


class QueueStatusResponse(BaseModel):
    """Queue health metrics."""

    queue_depth: int = Field(
        ...,
        description="Number of jobs in the queue",
        examples=[12],
    )
    backpressure_threshold: int = Field(
        ...,
        description="Max queue depth before rejecting new jobs",
        examples=[100],
    )
    is_overloaded: bool = Field(
        ...,
        description="Whether the queue is at or above the backpressure threshold",
        examples=[False],
    )
