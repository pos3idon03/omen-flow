"""Request/Response DTOs for approval endpoints."""

import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field


class ResolveApprovalRequest(BaseModel):
    """Approve or reject a pending approval request."""

    decision: str = Field(
        ...,
        pattern="^(approved|rejected)$",
        description="Resolution decision. Allowed values: 'approved', 'rejected'",
        examples=["approved"],
    )
    feedback: Optional[str] = Field(
        None,
        description="Optional reviewer comment (typically provided when rejecting)",
        examples=["Rejected — the generated email contains PII."],
    )


class ApprovalResponse(BaseModel):
    """Full approval record returned by read endpoints."""

    id: uuid.UUID = Field(
        ...,
        description="Unique approval identifier",
        examples=["e5f6a7b8-9012-cdef-3456-7890abcdef01"],
    )
    workflow_id: str = Field(
        ...,
        description="UUID of the workflow that generated this approval",
        examples=["a1b2c3d4-5678-9abc-def0-1234567890ab"],
    )
    workflow_name: str = Field(
        ...,
        description="Human-readable workflow name",
        examples=["Email Outreach Pipeline"],
    )
    thread_id: str = Field(
        ...,
        description="Execution thread that produced the approval",
        examples=["thrd_abc123"],
    )
    node_name: str = Field(
        ...,
        description="Name of the workflow node that requested approval",
        examples=["review_draft"],
    )
    title: str = Field(
        ...,
        description="Short approval request title shown in the UI",
        examples=["Review outbound email"],
    )
    description: str = Field(
        ...,
        description="Detailed description of what needs to be approved",
    )
    status: str = Field(
        ...,
        description="Current approval status: 'pending', 'approved', 'rejected', or 'superseded' (out of date)",
        examples=["pending"],
    )
    operational_role_id: Optional[uuid.UUID] = Field(
        None,
        description="Operational role that should resolve this approval, if scoped",
    )
    operational_role_name: Optional[str] = Field(
        None,
        description="Display name of the operational role",
    )
    requested_by: Optional[uuid.UUID] = Field(
        None,
        description="User ID of the person who triggered the workflow run",
    )
    requested_by_name: Optional[str] = Field(
        None,
        description="Display name of the requester",
    )
    requested_by_email: Optional[str] = Field(
        None,
        description="Email address of the requester, when known. Only in the lists of approvals",
    )
    resolved_by: Optional[uuid.UUID] = Field(
        None,
        description="User ID of the reviewer who resolved the approval",
    )
    resolved_at: Optional[str] = Field(
        None,
        description="Resolution timestamp (ISO 8601)",
    )
    created_at: Optional[str] = Field(
        None,
        description="Creation timestamp (ISO 8601)",
    )
    expires_at: Optional[str] = Field(
        None,
        description="When a pending request is rejected by the system (ISO 8601). None when it never expires",
    )
    metadata: Optional[dict[str, Any]] = Field(
        None,
        description="Extra context attached by the node (e.g. draft content, diff preview, cost estimate)",
    )
    run_id: Optional[str] = Field(
        None,
        description="LangGraph run ID associated with this approval",
    )


class ApprovalListResponse(BaseModel):
    """Paginated list of approvals."""

    approvals: list[ApprovalResponse] = Field(..., description="List of approval records")
    total: int = Field(..., description="Total number of approvals matching the query")


class CategorisedApprovalsResponse(BaseModel):
    """Approvals grouped by the current user's relationship."""

    to_give: list[ApprovalResponse] = Field(
        default_factory=list,
        description="Approvals awaiting this user's decision",
        examples=[[]],
    )
    to_receive: list[ApprovalResponse] = Field(
        default_factory=list,
        description="Approvals this user requested",
        examples=[[]],
    )
    done: list[ApprovalResponse] = Field(
        default_factory=list,
        description="Resolved approvals",
        examples=[[]],
    )
