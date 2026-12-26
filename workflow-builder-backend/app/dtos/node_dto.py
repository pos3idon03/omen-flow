"""Request/Response DTOs for node endpoints."""

import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.dtos.attachment_dto import AttachmentPayload
from app.dtos.edge_dto import EdgeResponse


class CreateNodeRequest(BaseModel):
    """Add a new node to a workflow."""

    node_type: str = Field(
        ...,
        description=(
            "One of: agent, transformer (a Code step), router (a Decision), human (an Approval), start, end, trigger. "
            "A workflow has at most one start and one end."
        ),
        examples=["agent", "router", "human"],
    )
    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Human-readable node label shown on the canvas",
        examples=["Summariser Agent"],
    )
    description: str = Field(
        "",
        description="Optional longer explanation of the node's purpose",
    )
    config: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Type-specific configuration (llm_config, prompt, skills, etc.). "
            "agent: with agent_link ({agent_id, version}) the step has the config of that agent, and nothing else that is "
            "sent counts but step_instructions. version is null for always the newest, 'current' for the one of now, or the "
            "sha of a version. "
            "transformer: transform_type is 'code'. "
            "router: router_type is 'rule' (conditions: an ordered list of {field, operator, value, target}, where operator is "
            "contains, equals, greater_than or less_than and target is a node id, and otherwise_route) or 'decision' "
            "(decision_instructions, decision_threshold, low_confidence_route). "
            "human: expires_after_minutes is how long a reviewer may take before the request is rejected, "
            "from 1 to 525600. Without it the request never expires."
        ),
    )
    department_id: Optional[str] = Field(
        None,
        description="Optional department this node belongs to",
        examples=["dept_sales"],
    )


class UpdateNodeRequest(BaseModel):
    """Partial update of an existing node."""

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="New node name (omit to keep current)",
    )
    description: Optional[str] = Field(
        None,
        description="New description (omit to keep current)",
    )
    config: Optional[dict[str, Any]] = Field(
        None,
        description="Replacement type-specific configuration; merged at top level",
    )
    department_id: Optional[str] = Field(
        None,
        description="New department assignment (omit to keep current)",
    )


class NodeResponse(BaseModel):
    """Single node returned by CRUD endpoints."""

    id: uuid.UUID = Field(..., description="Node unique identifier")
    workflow_id: uuid.UUID = Field(..., description="Parent workflow ID")
    node_type: str = Field(
        ...,
        description=(
            "Node type. One of: agent, transformer, router, human, start, end, trigger. "
            "Older workflows can have the retired supervisor, rag and document_ingestion."
        ),
        examples=["agent"],
    )
    name: str = Field(..., description="Node display name")
    description: str = Field(..., description="Node description")
    config: dict[str, Any] = Field(
        ...,
        description="Type-specific configuration (llm_config, prompt, skills, tools, etc.)",
    )
    department_id: Optional[str] = Field(
        None,
        description="Department this node belongs to, if any",
    )


class CreateNodeResponse(BaseModel):
    """Response for node creation."""

    node: NodeResponse = Field(..., description="The newly created node")
    auto_created_nodes: list[dict] = Field(
        default_factory=list,
        description="Any nodes auto-created as side-effects. None are at present",
    )
    auto_created_edges: list[EdgeResponse] = Field(
        default_factory=list,
        description="Any edges auto-created to connect auto-created nodes",
    )


class UpdateNodePositionRequest(BaseModel):
    """Update the canvas position of a node."""

    x: float = Field(..., description="Horizontal position on the workflow canvas", examples=[320.5])
    y: float = Field(..., description="Vertical position on the workflow canvas", examples=[180.0])


class NodeListResponse(BaseModel):
    """Paginated list of nodes for a workflow."""

    nodes: list[NodeResponse] = Field(..., description="Node objects in this page")
    total: int = Field(..., description="Total number of nodes in the workflow", examples=[12])


class TestNodeRequest(BaseModel):
    """Send a test message to a single agent node outside of full workflow execution."""

    message: str = Field(
        ...,
        description="Test query to send to the agent",
        examples=["Summarise the uploaded document"],
    )
    attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        description="Optional attachment metadata for the test message",
    )
