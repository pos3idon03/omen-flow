"""Request/Response DTOs for workflow and agent exchange (export/import)."""

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


CURRENT_SCHEMA_VERSION = "1.0"


class ExportBundleRequest(BaseModel):
    """Select which workflows and/or agents to include in the export bundle."""

    workflow_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description="Workflow UUIDs to export",
        examples=[["a1b2c3d4-5678-9abc-def0-1234567890ab"]],
    )
    agent_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description="Standalone agent UUIDs to export",
        examples=[["b2c3d4e5-6789-abcd-ef01-234567890abc"]],
    )
    source_instance: str = Field(
        default="",
        max_length=255,
        description="Optional label identifying the source deployment (e.g. 'production-eu')",
        examples=["production-eu"],
    )


class ExportedWorkflow(BaseModel):
    """A single workflow inside an export bundle."""

    id: str = Field(..., description="Original workflow UUID")
    name: str = Field(..., description="Workflow display name")
    description: str = Field(default="", description="Workflow description")
    nodes: list[dict[str, Any]] = Field(..., description="Node definitions")
    edges: list[dict[str, Any]] = Field(..., description="Edge definitions")
    state_config: dict[str, Any] = Field(
        default_factory=dict,
        description="Workflow-level state schema",
    )
    memory_config: dict[str, Any] = Field(
        default_factory=dict,
        description="Memory / checkpointer configuration",
    )
    pii_guard_config: Optional[dict[str, Any]] = Field(
        None,
        description="PII guardrail settings if configured",
    )


class ExportedAgent(BaseModel):
    """A single standalone agent inside an export bundle."""

    id: str = Field(..., description="Original agent UUID")
    name: str = Field(..., description="Agent display name")
    description: str = Field(default="", description="Agent description")
    config: dict[str, Any] = Field(
        default_factory=dict,
        description="Agent configuration (llm_config, prompt, skills, etc.)",
    )


class ExportBundleResponse(BaseModel):
    """Complete export bundle envelope."""

    schema_version: str = Field(
        default=CURRENT_SCHEMA_VERSION,
        description="Bundle format version for forward-compatibility",
    )
    exported_at: datetime = Field(
        ...,
        description="UTC timestamp of when the export was generated",
    )
    source_instance: str = Field(
        default="",
        description="Label of the source deployment",
    )
    workflows: list[ExportedWorkflow] = Field(
        default_factory=list,
        description="Exported workflow definitions",
    )
    agents: list[ExportedAgent] = Field(
        default_factory=list,
        description="Exported standalone agent definitions",
    )


class ImportWarning(BaseModel):
    """A single advisory message produced during import."""

    entity_type: str = Field(
        ...,
        description="Type of the entity that triggered the warning: 'workflow', 'agent', or 'node'",
        examples=["workflow", "agent", "node"],
    )
    entity_name: str = Field(
        ...,
        description="Name of the entity for context",
        examples=["Customer Support Bot"],
    )
    field: str = Field(
        ...,
        description="Field or reference that was affected",
        examples=["department_id", "llm_config.llm.name"],
    )
    message: str = Field(
        ...,
        description="Human-readable explanation",
        examples=["Cleared instance-specific department_id"],
    )


class ImportedEntityRef(BaseModel):
    """Mapping from the original ID to the newly created ID."""

    original_id: str = Field(..., description="UUID from the export bundle")
    new_id: str = Field(..., description="UUID created on this instance")
    name: str = Field(..., description="Entity display name")


class ImportBundleResponse(BaseModel):
    """Result of importing a bundle, including created entities and warnings."""

    workflows: list[ImportedEntityRef] = Field(
        default_factory=list,
        description="Workflows that were created",
    )
    agents: list[ImportedEntityRef] = Field(
        default_factory=list,
        description="Standalone agents that were created",
    )
    warnings: list[ImportWarning] = Field(
        default_factory=list,
        description="Non-fatal issues encountered during import",
    )
