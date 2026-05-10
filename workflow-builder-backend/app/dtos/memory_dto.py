"""DTOs for the workflow memories API."""

from typing import Optional

from pydantic import BaseModel, Field


class WorkflowMemoryResponse(BaseModel):
    """A single workflow memory entry."""

    id: str = Field(description="Unique memory identifier")
    workflow_id: Optional[str] = Field(default=None, description="Parent workflow ID")
    tool_id: Optional[str] = Field(default=None, description="Associated tool ID for tool-scoped memories")
    memory_type: str = Field(
        description="Category: lesson, tool_pattern, plan_outcome, or domain_insight",
    )
    scope: str = Field(description="Visibility scope: workflow, org, or tool")
    content: str = Field(description="The memory content")
    source_thread_id: str = Field(description="Thread that produced this memory")
    access_count: int = Field(description="Number of times this memory was retrieved")
    pinned: bool = Field(description="Whether this memory is always injected")
    source: str = Field(description="Origin: 'auto' (LLM-extracted) or 'human' (manually created/edited)")
    created_at: str = Field(description="ISO timestamp when the memory was created")


class UpdateMemoryRequest(BaseModel):
    """Request body for updating an existing memory."""

    content: Optional[str] = Field(default=None, min_length=1, max_length=500)
    memory_type: Optional[str] = Field(default=None, pattern=r"^(lesson|tool_pattern|plan_outcome|domain_insight)$")
    pinned: Optional[bool] = None


class CreateMemoryRequest(BaseModel):
    """Request body for manually creating a new memory."""

    content: str = Field(min_length=1, max_length=500)
    memory_type: str = Field(pattern=r"^(lesson|tool_pattern|plan_outcome|domain_insight)$")
    scope: str = Field(default="workflow", pattern=r"^(workflow|org|tool)$")
    pinned: bool = Field(default=True)
    tool_id: Optional[str] = Field(default=None, description="Tool ID when creating a tool-scoped memory")
