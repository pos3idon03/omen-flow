"""Request/Response DTOs for workflow endpoints."""

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class CreateWorkflowRequest(BaseModel):
    """Create a new workflow with a name and optional description."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Human-readable workflow name",
        examples=["Customer Support Bot", "Invoice Processor"],
    )
    description: str = Field(
        "",
        description="Optional longer explanation of what the workflow does",
        examples=["Handles tier-1 support tickets via chat"],
    )


class UpdateWorkflowRequest(BaseModel):
    """Partial update of workflow metadata and configuration."""

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="New workflow name (omit to keep current)",
        examples=["Customer Support Bot v2"],
    )
    description: Optional[str] = Field(
        None,
        description="New description (omit to keep current)",
    )
    state_config: Optional[dict[str, Any]] = Field(
        None,
        description="Workflow-level state schema. Keys are state variable names; values describe type and default.",
    )
    memory_config: Optional[dict[str, Any]] = Field(
        None,
        description="Memory / checkpointer settings. Expected keys: 'type' (sqlite | postgres), 'ttl_seconds', etc.",
    )
    use_soul: Optional[bool] = Field(
        None,
        description="Whether the steps get the company description (SOUL). Kept in the state; on until it is false (omit to keep current)",
    )


class UpdateGuardrailsRequest(BaseModel):
    """Per-workflow PII guardrail configuration."""

    enabled: Optional[bool] = Field(
        None,
        description="Enable or disable PII guardrails for this workflow",
    )
    strategy: Optional[str] = Field(
        None,
        description="PII handling strategy. Allowed values: 'redact', 'mask', 'block'",
        examples=["redact", "mask", "block"],
    )
    pii_types: Optional[list[str]] = Field(
        None,
        description="PII entity types to detect, e.g. EMAIL, PHONE, SSN",
        examples=[["EMAIL", "PHONE", "CREDIT_CARD"]],
    )
    apply_to_input: Optional[bool] = Field(
        None,
        description="Whether to apply PII guardrails to user input messages",
    )
    apply_to_output: Optional[bool] = Field(
        None,
        description="Whether to apply PII guardrails to assistant output messages",
    )
    hold_back_images: Optional[bool] = Field(
        None,
        description="Images cannot be checked for personal data, so they are not sent to a model. Needs apply_to_input",
    )
    whitelisted_emails: Optional[list[str]] = Field(
        None,
        description="Email addresses exempt from PII redaction",
        examples=[["support@example.com"]],
    )


class TriggerSummary(BaseModel):
    """Compact trigger info embedded in workflow list responses."""

    trigger_service: str = Field(
        ...,
        description="Service that fires the trigger, e.g. 'chat', 'telegram', 'slack'",
        examples=["chat", "telegram"],
    )


class WorkflowSummaryResponse(BaseModel):
    """Lightweight workflow info returned in list endpoints."""

    id: uuid.UUID = Field(..., description="Workflow unique identifier")
    name: str = Field(..., description="Workflow display name")
    description: str = Field(..., description="Workflow description")
    created_at: datetime = Field(..., description="UTC timestamp when the workflow was created")
    updated_at: Optional[datetime] = Field(None, description="UTC timestamp of the last update, or null if never updated")
    node_count: int = Field(..., description="Total number of nodes in the workflow", examples=[5])
    edge_count: int = Field(..., description="Total number of edges in the workflow", examples=[4])
    triggers: list[TriggerSummary] = Field(
        default_factory=list,
        description="Trigger nodes attached to this workflow",
    )
    pii_guard_config: Optional[dict[str, Any]] = Field(
        None,
        description="PII guardrail settings if configured. Keys: enabled, strategy, pii_types, hold_back_images",
    )
    schedule_config: Optional[dict[str, Any]] = Field(
        None,
        description="Cron-based schedule configuration if the workflow has a schedule trigger. Keys: cron, timezone",
    )


class WorkflowDetailResponse(BaseModel):
    """Full workflow data returned by the detail endpoint."""

    id: uuid.UUID = Field(..., description="Workflow unique identifier")
    name: str = Field(..., description="Workflow display name")
    description: str = Field(..., description="Workflow description")
    nodes: list[dict[str, Any]] = Field(
        ...,
        description="Ordered list of node objects with their config, position, etc.",
    )
    edges: list[dict[str, Any]] = Field(
        ...,
        description="Ordered list of edge objects connecting the nodes",
    )
    state: dict[str, Any] = Field(
        ...,
        description="Current workflow-level state schema and values",
    )
    memory: dict[str, Any] = Field(
        ...,
        description="Memory / checkpointer configuration",
    )
    created_at: datetime = Field(..., description="UTC timestamp when the workflow was created")
    updated_at: Optional[datetime] = Field(None, description="UTC timestamp of the last update")
    pii_guard_config: Optional[dict[str, Any]] = Field(
        None,
        description="PII guardrail settings if configured",
    )


class WorkflowManifestResponse(BaseModel):
    """Full exportable configuration of a workflow."""

    id: uuid.UUID = Field(..., description="Workflow unique identifier")
    name: str = Field(..., description="Workflow display name")
    description: str = Field(..., description="Workflow description")
    nodes: list[dict[str, Any]] = Field(
        ...,
        description="Complete node definitions including config and position",
    )
    edges: list[dict[str, Any]] = Field(
        ...,
        description="Complete edge definitions including conditions and handles",
    )
    state_config: dict[str, Any] = Field(
        ...,
        description="Workflow-level state schema",
    )
    memory_config: dict[str, Any] = Field(
        ...,
        description="Memory / checkpointer configuration",
    )
    pii_guard_config: Optional[dict[str, Any]] = Field(
        None,
        description="PII guardrail settings if configured",
    )


class LatestRunResponse(BaseModel):
    """The latest run that the caller has started from the dialog of a workflow."""

    run_id: str = Field(..., description="The run to follow. Its events are kept for an hour after it has ended")
    thread_id: str = Field(..., description="Its thread, for a next message or an answer")
    is_running: bool = Field(..., description="Whether it is queued or at work. False also while it waits for a person")
    is_waiting: bool = Field(..., description="Whether a person has to answer its question. Then ``open_question`` has it")
    open_question: Optional[dict[str, Any]] = Field(
        None, description="The question that it waits with, as the interrupt event had it, like that of an agent's chat",
    )
    message: str = Field(..., description="What the person asked")
    response: Optional[str] = Field(None, description="The answer, once it is done")
    error: Optional[str] = Field(None, description="Why there is no answer: it failed, was stopped, or nobody knows")
    started_at: datetime = Field(..., description="When the person asked (UTC)")
