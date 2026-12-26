"""Prompt model for template management of model instructions."""

import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.agent_link import link_of
from app.utils.errors import AgentOfStepGoneError, PromptShapeError


def prompt_of(config: dict[str, Any]) -> dict[str, Any]:
    """The prompt in the configuration of a node or an agent. ``PromptShapeError`` when it is no object.

    ``AgentOfStepGoneError`` for a step whose agent was deleted: without this it would run with no instructions.
    """
    if (link_of(config) or {}).get("missing"):
        raise AgentOfStepGoneError()
    prompt = config.get("prompt") or {}
    if not isinstance(prompt, dict):
        raise PromptShapeError()
    return prompt


class Prompt(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str = Field(default="", description="Human-readable name for the prompt")
    role: str = Field(default="", description="The role the LLM should assume")
    task: str = Field(default="", description="Execution protocol (SOP) — step-by-step instructions")
    constraints: str = Field(default="", description="Constraints or rules to follow")
    structure: str = Field(default="", description="Expected output structure")
    examples: str = Field(
        default="",
        description="Few-shot example plans showing expected agent pipelines for representative queries",
    )

    def update_prompt(
        self,
        name: Optional[str] = None,
        role: Optional[str] = None,
        task: Optional[str] = None,
        constraints: Optional[str] = None,
        structure: Optional[str] = None,
        examples: Optional[str] = None,
    ) -> None:
        if name is not None:
            self.name = name
        if role is not None:
            self.role = role
        if task is not None:
            self.task = task
        if constraints is not None:
            self.constraints = constraints
        if structure is not None:
            self.structure = structure
        if examples is not None:
            self.examples = examples

    def construct_prompt(self) -> str:
        parts: list[str] = []
        if self.role:
            parts.append(f"Role: {self.role}")
        if self.task:
            parts.append(f"Execution Protocol: {self.task}")
        if self.constraints:
            parts.append(f"Constraints: {self.constraints}")
        if self.structure:
            parts.append(f"Output Structure: {self.structure}")
        if self.examples:
            parts.append(f"Examples: {self.examples}")
        return "\n\n".join(parts)
