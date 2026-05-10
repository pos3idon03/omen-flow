"""DTOs for the Simulator V2 API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ScenarioDTO(BaseModel):
    input_message: str
    expected_output: str = ""
    input_attachments: list[dict[str, Any]] | None = None
    tags: list[str] = Field(default_factory=list)


class EvaluatorRuleDTO(BaseModel):
    type: str
    tool_name: str | None = None
    field: str | None = None
    value: Any = None
    min_count: int | None = None
    contains: str | None = None
    not_contains: str | None = None
    not_empty: bool = False
    pattern: str | None = None
    target: str | None = None
    must_match: bool = True
    sequence: list[str] | None = None
    strict: bool = False
    expected: str | None = None
    required: bool = True
    min_calls: int = 1
    check: str | None = None
    min_length: int | None = None
    max_length: int | None = None


class SuiteSettingsDTO(BaseModel):
    run_static_analysis: bool = True
    timeout_per_scenario_s: int = 120
    max_concurrent: int = 1


class CreateSuiteDTO(BaseModel):
    entity_type: str = Field(..., pattern="^(workflow|agent)$")
    entity_id: str
    name: str = "Default Suite"
    description: str = ""
    scenarios: list[ScenarioDTO] = Field(default_factory=list)
    evaluators: list[EvaluatorRuleDTO] = Field(default_factory=list)
    settings: SuiteSettingsDTO = Field(default_factory=SuiteSettingsDTO)


class UpdateSuiteDTO(BaseModel):
    name: str | None = None
    description: str | None = None
    scenarios: list[ScenarioDTO] | None = None
    evaluators: list[EvaluatorRuleDTO] | None = None
    settings: SuiteSettingsDTO | None = None


class RunSuiteDTO(BaseModel):
    run_label: str | None = None


class AnalyzeRequestDTO(BaseModel):
    entity_type: str = Field(..., pattern="^(workflow|agent)$")
    entity_id: str
