"""Request/Response DTOs for entity version history endpoints."""

from typing import Any, Optional

from pydantic import BaseModel, Field


class VersionSummaryResponse(BaseModel):
    """Summary of a single version in the entity's history."""

    sha: str = Field(
        description="Full SHA hash of the version commit.",
        examples=["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
    )
    short_sha: str = Field(
        description="Abbreviated SHA (first 7 characters) for display.",
        examples=["e3b0c44"],
    )
    message: str = Field(
        description="Human-readable commit message describing the change.",
        examples=["Updated system prompt for clarity"],
    )
    author: Optional[str] = Field(
        default=None,
        description="Username or identifier of the person who made the change.",
        examples=["jdoe"],
    )
    timestamp: str = Field(
        description="ISO-8601 timestamp of the version.",
        examples=["2025-04-21T10:30:00Z"],
    )


class VersionDetailResponse(VersionSummaryResponse):
    """Full version detail including the complete entity snapshot."""

    snapshot: dict[str, Any] = Field(
        description="Complete JSON snapshot of the entity at this version. Shape depends on the entity type (workflow, agent, etc.).",
    )


class VersionListResponse(BaseModel):
    """Paginated list of version history entries."""

    versions: list[VersionSummaryResponse] = Field(
        description="Version summary entries, ordered newest-first.",
    )
    total: int = Field(
        description="Total number of versions available for this entity.",
        examples=[14],
    )


class DiffResponse(BaseModel):
    """Unified diff between two versions of an entity."""

    diff: str = Field(
        description="Unified diff text showing changes between the two versions.",
        examples=["- old prompt line\n+ new prompt line"],
    )
    from_sha: str = Field(
        description="Full SHA of the older (base) version.",
        examples=["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
    )
    to_sha: str = Field(
        description="Full SHA of the newer (target) version.",
        examples=["a7f5d8c2e1b3f4a6d9c8b7e5f2a1d4c6e3b8f7a9d0c1e2b4f6a5d3c7e8b9f1a0"],
    )


class RevertRequest(BaseModel):
    """Request to revert an entity to a previous version."""

    change_summary: str = Field(
        default="",
        description="Optional message describing why the revert was performed, stored as the new version's commit message.",
        examples=["Reverting to pre-launch prompt"],
    )
