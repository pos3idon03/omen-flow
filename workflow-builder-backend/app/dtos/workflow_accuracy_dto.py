"""DTOs for the workflow accuracy simulator API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.dtos.attachment_dto import AttachmentPayload


# ---------------------------------------------------------------------------
# Scenario DTOs
# ---------------------------------------------------------------------------


class CreateScenarioRequest(BaseModel):
    """Create a new test scenario for accuracy simulation."""

    input_message: str = Field(
        ...,
        min_length=1,
        description="The user prompt to send to the workflow.",
        examples=["Summarise last month's sales report."],
    )
    expected_output: str = Field(
        ...,
        min_length=1,
        description="The ideal/reference response the workflow should produce.",
        examples=["Total sales in March were $1.2M, up 8% from February."],
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Free-form tags for filtering and grouping scenarios.",
        examples=[["regression", "finance"]],
    )
    input_attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        description="Files to attach to the input message during execution.",
    )
    expected_output_attachments: list[AttachmentPayload] = Field(
        default_factory=list,
        description="Reference attachments expected in the ideal output.",
    )


class UpdateScenarioRequest(BaseModel):
    """Partial update for an existing scenario. Only supplied fields are changed."""

    input_message: Optional[str] = Field(
        default=None,
        description="Updated user prompt.",
    )
    expected_output: Optional[str] = Field(
        default=None,
        description="Updated ideal/reference response.",
    )
    status: Optional[str] = Field(
        default=None,
        description="Scenario review status. Allowed values: 'approved', 'draft', 'archived'.",
        examples=["approved"],
    )
    tags: Optional[list[str]] = Field(
        default=None,
        description="Replacement tag list (full overwrite).",
        examples=[["regression", "finance"]],
    )
    input_attachments: Optional[list[AttachmentPayload]] = Field(
        default=None,
        description="Replacement input attachment list.",
    )
    expected_output_attachments: Optional[list[AttachmentPayload]] = Field(
        default=None,
        description="Replacement expected output attachment list.",
    )


class ScenarioResponse(BaseModel):
    """Full representation of a test scenario."""

    id: uuid.UUID = Field(
        description="Unique scenario identifier.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    workflow_id: uuid.UUID = Field(
        description="UUID of the workflow this scenario belongs to.",
        examples=["b3f1a2c4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    input_message: str = Field(
        description="The user prompt sent to the workflow.",
        examples=["Summarise last month's sales report."],
    )
    expected_output: str = Field(
        description="The ideal/reference response.",
        examples=["Total sales in March were $1.2M, up 8% from February."],
    )
    tags: list[str] = Field(
        default=[],
        description="Free-form tags for filtering and grouping.",
        examples=[["regression", "finance"]],
    )
    status: str = Field(
        default="approved",
        description="Scenario review status. Values: 'approved', 'draft', 'archived'.",
        examples=["approved"],
    )
    input_attachments: list[dict[str, Any]] = Field(
        default=[],
        description="Serialised attachment metadata for input files. Keys match AttachmentPayload fields.",
    )
    expected_output_attachments: list[dict[str, Any]] = Field(
        default=[],
        description="Serialised attachment metadata for expected output files.",
    )
    created_at: datetime | None = Field(
        default=None,
        description="ISO-8601 creation timestamp.",
    )


# ---------------------------------------------------------------------------
# Accuracy run DTOs
# ---------------------------------------------------------------------------


class StartAccuracyRunRequest(BaseModel):
    """Kick off an accuracy simulation run against a workflow."""

    run_label: Optional[str] = Field(
        default=None,
        description="Optional human-readable label for the run.",
        examples=["v2.1 prompt change"],
    )
    scenario_ids: Optional[list[str]] = Field(
        default=None,
        description="Specific scenario UUIDs to run. Null or empty runs all approved scenarios.",
        examples=[["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"]],
    )


class ScenarioDimension(BaseModel):
    """A single evaluation dimension score for a scenario result."""

    name: str = Field(
        description="Dimension name (e.g. 'correctness', 'completeness', 'quality').",
        examples=["correctness"],
    )
    score: float = Field(
        description="Score for this dimension on a 0–1 scale.",
        examples=[0.85],
    )
    explanation: str = Field(
        description="Free-text reasoning for the assigned score.",
        examples=["The response correctly identified the sales figure but missed the percentage."],
    )


class ScenarioRunResult(BaseModel):
    """Result of running a single scenario against the workflow."""

    scenario_id: str = Field(
        description="UUID of the scenario that was executed.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    input_message: str = Field(
        description="The user prompt that was sent.",
        examples=["Summarise last month's sales report."],
    )
    expected_output: str = Field(
        description="The ideal/reference response.",
    )
    actual_output: str = Field(
        description="The workflow's actual response.",
    )
    passed: bool = Field(
        description="Whether the scenario met the passing threshold.",
        examples=[True],
    )
    score: float = Field(
        description="Weighted overall score on a 0–1 scale.",
        examples=[0.88],
    )
    dimensions: list[ScenarioDimension] = Field(
        default=[],
        description="Per-dimension breakdown of the evaluation.",
    )
    explanation: str = Field(
        default="",
        description="Summary explanation for the overall score.",
    )
    latency_s: float = Field(
        default=0.0,
        description="Wall-clock execution time in seconds.",
        examples=[3.42],
    )


class AccuracyRunSummary(BaseModel):
    """Aggregate scores across all scenarios in an accuracy run."""

    avg_correctness: float = Field(
        default=0.0,
        description="Average correctness score on a 0–1 scale.",
        examples=[0.82],
    )
    avg_completeness: float = Field(
        default=0.0,
        description="Average completeness score on a 0–1 scale.",
        examples=[0.76],
    )
    avg_quality: float = Field(
        default=0.0,
        description="Average quality score on a 0–1 scale.",
        examples=[0.89],
    )
    avg_latency_s: float = Field(
        default=0.0,
        description="Average scenario execution time in seconds.",
        examples=[4.1],
    )


class AccuracyRunResponse(BaseModel):
    """Full representation of a completed or in-progress accuracy run."""

    id: uuid.UUID = Field(
        description="Unique run identifier.",
        examples=["f6a7b8c9-d0e1-4f2a-b3c4-d5e6f7a8b9c0"],
    )
    workflow_id: uuid.UUID = Field(
        description="UUID of the workflow under test.",
        examples=["b3f1a2c4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    status: str = Field(
        description="Run lifecycle status. Allowed values: 'pending', 'running', 'completed', 'failed'.",
        examples=["completed"],
    )
    total_scenarios: int = Field(
        default=0,
        description="Total number of scenarios included in the run.",
        examples=[10],
    )
    passed: int = Field(
        default=0,
        description="Number of scenarios that met the passing threshold.",
        examples=[8],
    )
    failed: int = Field(
        default=0,
        description="Number of scenarios that did not pass.",
        examples=[2],
    )
    overall_score: float | None = Field(
        default=None,
        description="Weighted overall score on a 0–1 scale, or null while running.",
        examples=[0.84],
    )
    results: list[dict[str, Any]] = Field(
        default=[],
        description="Per-scenario result dicts. Each entry has keys: scenario_id, score, passed, dimensions, explanation, latency_s.",
    )
    summary: dict[str, Any] = Field(
        default={},
        description="Aggregate summary dict with keys: avg_correctness, avg_completeness, avg_quality, avg_latency_s.",
    )
    run_label: str | None = Field(
        default=None,
        description="Optional human-readable label for the run.",
        examples=["v2.1 prompt change"],
    )
    is_baseline: bool = Field(
        default=False,
        description="Whether this run is marked as the baseline for comparison.",
        examples=[False],
    )
    started_at: datetime | None = Field(
        default=None,
        description="ISO-8601 timestamp when execution began.",
    )
    completed_at: datetime | None = Field(
        default=None,
        description="ISO-8601 timestamp when execution finished.",
    )
    created_at: datetime | None = Field(
        default=None,
        description="ISO-8601 timestamp when the run record was created.",
    )


class AccuracyBaselineResponse(BaseModel):
    """Acknowledgement that a run has been marked as the accuracy baseline."""

    status: str = Field(
        default="ok",
        description="Always 'ok' on success",
        examples=["ok"],
    )
    baseline_run_id: str = Field(
        ...,
        description="ID of the run marked as baseline",
        examples=["f6a7b8c9-d0e1-4f2a-b3c4-d5e6f7a8b9c0"],
    )


class AccuracyRunListItem(BaseModel):
    """Lightweight summary of an accuracy run for list views."""

    id: uuid.UUID = Field(
        description="Unique run identifier.",
        examples=["f6a7b8c9-d0e1-4f2a-b3c4-d5e6f7a8b9c0"],
    )
    workflow_id: uuid.UUID = Field(
        description="UUID of the workflow under test.",
        examples=["b3f1a2c4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    status: str = Field(
        description="Run lifecycle status. Values: 'pending', 'running', 'completed', 'failed'.",
        examples=["completed"],
    )
    total_scenarios: int = Field(
        default=0,
        description="Total scenarios in this run.",
        examples=[10],
    )
    passed: int = Field(
        default=0,
        description="Number of passing scenarios.",
        examples=[8],
    )
    failed: int = Field(
        default=0,
        description="Number of failing scenarios.",
        examples=[2],
    )
    overall_score: float | None = Field(
        default=None,
        description="Weighted overall score on a 0–1 scale, or null while running.",
        examples=[0.84],
    )
    summary: dict[str, Any] = Field(
        default={},
        description="Aggregate summary dict with keys: avg_correctness, avg_completeness, avg_quality, avg_latency_s.",
    )
    run_label: str | None = Field(
        default=None,
        description="Human-readable label.",
        examples=["v2.1 prompt change"],
    )
    is_baseline: bool = Field(
        default=False,
        description="Whether this run is the baseline.",
        examples=[False],
    )
    created_at: datetime | None = Field(
        default=None,
        description="ISO-8601 creation timestamp.",
    )
