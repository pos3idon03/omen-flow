"""Request/Response DTOs for edge endpoints."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field


class CreateEdgeRequest(BaseModel):
    """Create a directed edge between two nodes in a workflow."""

    source_id: uuid.UUID = Field(
        ...,
        description="Source node ID",
        examples=["a1b2c3d4-e5f6-7890-abcd-ef1234567890"],
    )
    target_id: uuid.UUID = Field(
        ...,
        description="Target node ID",
        examples=["b2c3d4e5-f6a7-8901-bcde-f12345678901"],
    )
    condition: Optional[str] = Field(
        None,
        description=(
            "For an edge that leaves a human node: 'approved' or 'rejected', or null for one edge that every answer follows. "
            "The edges of a router need none, as its config says where it leads. Null for all others."
        ),
        examples=["approved"],
    )
    source_handle: Optional[str] = Field(
        None,
        description="Source handle ID chosen by the user during connection",
        examples=["handle-right"],
    )
    target_handle: Optional[str] = Field(
        None,
        description="Target handle ID chosen by the user during connection",
        examples=["handle-left"],
    )


class EdgeResponse(BaseModel):
    """Single edge returned by CRUD and list endpoints."""

    id: uuid.UUID = Field(..., description="Edge unique identifier")
    workflow_id: uuid.UUID = Field(..., description="Parent workflow ID")
    source_id: uuid.UUID = Field(..., description="Source node ID")
    target_id: uuid.UUID = Field(..., description="Target node ID")
    condition: Optional[str] = Field(
        None,
        description="'approved' or 'rejected' for an edge of a human node; null for unconditional edges",
    )
    source_handle: Optional[str] = Field(
        None,
        description="Source handle ID on the canvas",
    )
    target_handle: Optional[str] = Field(
        None,
        description="Target handle ID on the canvas",
    )


class CreateEdgeResponse(BaseModel):
    """Response for edge creation, includes auto-created bridge nodes/edges."""

    primary_edge: EdgeResponse = Field(
        ...,
        description="The edge that was explicitly created",
    )
    auto_created_nodes: list[dict] = Field(
        default_factory=list,
        description="Bridge nodes auto-created to satisfy graph constraints",
    )
    auto_created_edges: list[EdgeResponse] = Field(
        default_factory=list,
        description="Additional edges auto-created alongside bridge nodes",
    )


class EdgeListResponse(BaseModel):
    """Paginated list of edges for a workflow."""

    edges: list[EdgeResponse] = Field(..., description="Edge objects in this page")
    total: int = Field(..., description="Total number of edges in the workflow", examples=[8])
