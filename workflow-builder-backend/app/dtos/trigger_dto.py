"""Request/Response DTOs for trigger and webhook endpoints."""

import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field


class ActivateTriggerRequest(BaseModel):
    """Activate (or re-activate) a workflow trigger."""

    trigger_node_id: Optional[str] = Field(
        None,
        description="Explicit trigger node ID; auto-detected if omitted",
        examples=["trigger_gmail_01"],
    )


class TriggerItemStatus(BaseModel):
    """Status snapshot of a single trigger within a workflow."""

    trigger_id: uuid.UUID = Field(
        ...,
        description="Unique trigger record identifier",
        examples=["b2c3d4e5-6789-abcd-ef01-234567890abc"],
    )
    trigger_node_id: Optional[uuid.UUID] = Field(
        None,
        description="Workflow node that owns this trigger",
    )
    trigger_service: Optional[str] = Field(
        None,
        description="External service powering the trigger: 'chat', 'gmail', 'outlook', 'telegram'",
        examples=["gmail"],
    )
    is_active: bool = Field(
        False,
        description="Whether the trigger is currently listening for events",
    )
    event_key: Optional[str] = Field(
        None,
        description="Service-specific event identifier (e.g. Gmail historyId, Outlook subscriptionId)",
        examples=["hst_12345"],
    )
    watch_expiration: Optional[str] = Field(
        None,
        description="Expiration timestamp for the external watch/subscription (ISO 8601)",
    )


class TriggerStatusResponse(BaseModel):
    """Aggregated trigger status for a workflow."""

    workflow_id: uuid.UUID = Field(
        ...,
        description="Workflow these triggers belong to",
        examples=["a1b2c3d4-5678-9abc-def0-1234567890ab"],
    )
    any_active: bool = Field(
        False,
        description="True if at least one trigger in the workflow is active",
    )
    triggers: list[TriggerItemStatus] = Field(
        default_factory=list,
        description="Per-trigger status details",
    )


class TriggerActionResponse(BaseModel):
    """Result of an activate/deactivate action on a single trigger."""

    workflow_id: uuid.UUID = Field(
        ...,
        description="Parent workflow identifier",
    )
    trigger_id: uuid.UUID = Field(
        ...,
        description="Trigger that was acted on",
    )
    action: str = Field(
        ...,
        description="Action that was performed: 'activate' or 'deactivate'",
        examples=["activate"],
    )
    is_active: bool = Field(
        ...,
        description="Trigger active state after the action",
    )
    message: str = Field(
        "",
        description="Human-readable result summary",
        examples=["Gmail watch registered successfully"],
    )


class BulkTriggerActionResponse(BaseModel):
    """Result of a bulk activate/deactivate action across all triggers in a workflow."""

    workflow_id: uuid.UUID = Field(
        ...,
        description="Workflow the bulk action was applied to",
    )
    action: str = Field(
        ...,
        description="Bulk action performed: 'activate' or 'deactivate'",
        examples=["deactivate"],
    )
    results: list[TriggerActionResponse] = Field(
        default_factory=list,
        description="Per-trigger action results",
    )
    message: str = Field(
        "",
        description="Overall summary message",
        examples=["2 triggers deactivated"],
    )


class WebhookPayload(BaseModel):
    """Generic inbound webhook payload wrapper."""

    service: str = Field(
        ...,
        description="Originating service identifier: 'gmail', 'outlook', 'telegram', etc.",
        examples=["gmail"],
    )
    event_key: str = Field(
        ...,
        description="Service-specific event key used to route the webhook to the correct trigger",
        examples=["hst_12345"],
    )
    raw: dict[str, Any] = Field(
        default_factory=dict,
        description="Raw webhook body as received from the service (varies by provider)",
    )
