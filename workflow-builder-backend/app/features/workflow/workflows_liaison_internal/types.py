"""Typed payloads and results for workflows_liaison_internal routing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class LiaisonWorkflowRef:
    """Minimal workflow identity exposed to the liaison LLM."""

    id: str
    name: str
    description: str

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description or "",
        }


@dataclass
class RoutingContextInput:
    """Optional clarification / rejection context for follow-up routing rounds."""

    user_message: str
    prior_suggested_workflow_id: str | None = None
    prior_suggested_workflow_name: str | None = None
    rejection_reason: str | None = None
    clarification_notes: str | None = None


@dataclass
class LiaisonRouteResult:
    """Structured LLM output after validation against the candidate set."""

    primary_workflow_id: str | None
    ranked_alternatives: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.primary_workflow_id

    @classmethod
    def empty(cls) -> LiaisonRouteResult:
        return cls(primary_workflow_id=None, ranked_alternatives=[])


@dataclass
class AttachmentGateResult:
    """Whether routing must wait for a user-provided attachment description."""

    needs_context: bool
    prompt_for_user: str = ""


@dataclass
class MatchPresentation:
    """Workflow match shapes returned to HTTP clients (chat /match)."""

    matched_workflow: dict[str, str] | None
    alternatives: list[dict[str, str]]

    def as_api_dict(self) -> dict[str, Any]:
        return {
            "matched_workflow": self.matched_workflow,
            "alternatives": self.alternatives,
        }
