"""DTOs for Deep Agent execution mode configuration."""

from typing import Literal

from pydantic import BaseModel, Field


class DeepAgentConfig(BaseModel):
    """Per-node config options for the ``deep_agent`` execution mode."""

    enable_subagents: bool = Field(
        default=True,
        description="Allow deep agent to delegate focused subtasks to subagents.",
        examples=[True],
    )
    enable_filesystem: bool = Field(
        default=True,
        description="Allow deep agent to use filesystem tools for context management.",
        examples=[False],
    )
    max_subagent_depth: int = Field(
        default=2,
        ge=1,
        le=5,
        description="Maximum delegation depth for deep agent subtasks.",
        examples=[2],
    )
    interrupt_tools: list[str] = Field(
        default_factory=list,
        description="Tool names that require human approval before execution.",
        examples=[["send_email", "delete_file"]],
    )
    enable_memory: bool = Field(
        default=True,
        description="Inject cross-run memories into the deep agent's virtual filesystem.",
    )
    backend_type: Literal["state", "store", "sandbox"] = Field(
        default="state",
        description="Virtual filesystem backend: 'state' (ephemeral), 'store' (persistent), 'sandbox' (isolated execution).",
    )
    enable_skills: bool = Field(
        default=False,
        description="Load tool instructions as SDK skills for progressive disclosure.",
    )
