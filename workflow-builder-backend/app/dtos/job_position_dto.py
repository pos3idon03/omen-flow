"""Request/Response DTOs for job position endpoints."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field


class CreateJobPositionRequest(BaseModel):
    """Create a new job position within a department."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Display name of the job position.",
        examples=["Senior Software Engineer"],
    )
    description: str = Field(
        default="",
        description="Free-text description of the role and its responsibilities.",
        examples=["Responsible for designing and building backend services."],
    )
    department_id: Optional[str] = Field(
        default=None,
        description="UUID of the department this position belongs to, or null for unassigned.",
        examples=["c1d2e3f4-5678-4a9b-b1c2-d3e4f5a6b7c8"],
    )
    icon: str = Field(
        default="Briefcase",
        max_length=50,
        description="Lucide icon name for visual identification.",
        examples=["Briefcase"],
    )
    icon_color: str = Field(
        default="bg-slate-500",
        max_length=50,
        description="Tailwind background class for the icon avatar.",
        examples=["bg-blue-500"],
    )


class UpdateJobPositionRequest(BaseModel):
    """Partial update for an existing job position. Only supplied fields are changed."""

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="Updated display name.",
        examples=["Lead Software Engineer"],
    )
    description: Optional[str] = Field(
        default=None,
        description="Updated description text.",
    )
    department_id: Optional[str] = Field(
        default=None,
        description="UUID of the new department, or null to unassign.",
        examples=["c1d2e3f4-5678-4a9b-b1c2-d3e4f5a6b7c8"],
    )
    icon: Optional[str] = Field(
        default=None,
        max_length=50,
        description="Updated Lucide icon name.",
        examples=["Code"],
    )
    icon_color: Optional[str] = Field(
        default=None,
        max_length=50,
        description="Updated Tailwind background class.",
        examples=["bg-blue-500"],
    )


class WorkflowSummary(BaseModel):
    """Lightweight reference to a workflow linked to a job position."""

    id: str = Field(
        description="UUID of the workflow.",
        examples=["b3f1a2c4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    name: str = Field(
        description="Human-readable workflow name.",
        examples=["Customer Onboarding"],
    )
    description: str = Field(
        default="",
        description="Short description of the workflow.",
    )


class AgentSummary(BaseModel):
    """Lightweight reference to an agent linked to a job position."""

    id: str = Field(
        description="UUID of the agent.",
        examples=["d4e5f6a7-b8c9-4d0e-f1a2-b3c4d5e6f7a8"],
    )
    name: str = Field(
        description="Human-readable agent name.",
        examples=["Research Assistant"],
    )
    description: str = Field(
        default="",
        description="Short description of the agent.",
    )


class JobPositionResponse(BaseModel):
    """Full representation of a job position with linked resources."""

    id: uuid.UUID = Field(
        description="Unique identifier for the job position.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    name: str = Field(
        description="Display name of the job position.",
        examples=["Senior Software Engineer"],
    )
    description: str = Field(
        description="Free-text description of the role.",
    )
    icon: str = Field(
        default="Briefcase",
        description="Lucide icon name for visual identification.",
        examples=["Briefcase"],
    )
    icon_color: str = Field(
        default="bg-slate-500",
        description="Tailwind background class for the icon avatar.",
        examples=["bg-blue-500"],
    )
    department_id: Optional[str] = Field(
        default=None,
        description="UUID of the parent department, or null if unassigned.",
        examples=["c1d2e3f4-5678-4a9b-b1c2-d3e4f5a6b7c8"],
    )
    department_name: Optional[str] = Field(
        default=None,
        description="Resolved name of the parent department.",
        examples=["Engineering"],
    )
    workflows: list[WorkflowSummary] = Field(
        default_factory=list,
        description="Workflows allocated to this job position.",
    )
    agents: list[AgentSummary] = Field(
        default_factory=list,
        description="Agents allocated to this job position.",
    )
    created_at: Optional[str] = Field(
        default=None,
        description="ISO-8601 creation timestamp.",
        examples=["2025-04-21T10:30:00Z"],
    )
    updated_at: Optional[str] = Field(
        default=None,
        description="ISO-8601 last-update timestamp.",
        examples=["2025-04-21T14:15:00Z"],
    )


class JobPositionListResponse(BaseModel):
    """Paginated list of job positions."""

    job_positions: list[JobPositionResponse] = Field(
        description="Job position entries.",
    )
    total: int = Field(
        description="Total number of job positions matching the query.",
        examples=[5],
    )


class AllocatedWorkflowsResponse(BaseModel):
    """Workflows currently allocated to a job position."""

    workflows: list[WorkflowSummary] = Field(
        default_factory=list,
        description="Workflows allocated to the position",
    )


class AllocatedAgentsResponse(BaseModel):
    """Agents currently allocated to a job position."""

    agents: list[AgentSummary] = Field(
        default_factory=list,
        description="Agents allocated to the position",
    )


class AllocateWorkflowsRequest(BaseModel):
    """Assign one or more workflows to a job position."""

    workflow_ids: list[str] = Field(
        description="List of workflow UUIDs to allocate.",
        examples=[["b3f1a2c4-5678-4d9e-a1b2-c3d4e5f6a7b8"]],
    )


class AllocateAgentsRequest(BaseModel):
    """Assign one or more agents to a job position."""

    agent_ids: list[str] = Field(
        description="List of agent UUIDs to allocate.",
        examples=[["d4e5f6a7-b8c9-4d0e-f1a2-b3c4d5e6f7a8"]],
    )
