"""Request/Response DTOs for the tool playground endpoint."""

from typing import Any, Optional

from pydantic import BaseModel, Field

from app.dtos.attachment_dto import AttachmentPayload


class PlaygroundRequest(BaseModel):
    """Natural-language prompt to test against the tool playground."""

    prompt: str = Field(
        description="Natural-language instruction for the playground agent to execute.",
        examples=["Find the LinkedIn profile for Acme Corp and summarise their latest posts."],
    )
    attachments: list[AttachmentPayload] | None = Field(
        default=None,
        description="Optional file attachments to include with the prompt message.",
    )


class PlaygroundStep(BaseModel):
    """A single tool invocation step within a playground execution."""

    tool_name: str = Field(
        description="Name of the MCP tool that was called.",
        examples=["linkedin_search_company"],
    )
    tool_args: dict[str, Any] = Field(
        default_factory=dict,
        description="Arguments passed to the tool. Keys and values depend on the tool's input schema.",
        examples=[{"query": "Acme Corp"}],
    )
    result: Any = Field(
        default=None,
        description="Raw result returned by the tool (type varies per tool).",
    )
    success: bool = Field(
        description="Whether the tool call completed without error.",
        examples=[True],
    )
    error: Optional[str] = Field(
        default=None,
        description="Error message if the tool call failed.",
        examples=["Connection timeout after 30s"],
    )


class PlaygroundResponse(BaseModel):
    """Result of a complete playground execution."""

    plan: str = Field(
        default="",
        description="The step-by-step plan the agent produced before executing tools.",
    )
    thinking: str = Field(
        default="",
        description="The agent's chain-of-thought reasoning (plan + execution combined).",
    )
    steps: list[PlaygroundStep] = Field(
        default_factory=list,
        description="Ordered list of tool invocation steps the agent performed.",
    )
    final_answer: str = Field(
        default="",
        description="The agent's synthesised natural-language answer after running tools.",
    )
    success: bool = Field(
        default=True,
        description="Whether the overall playground run succeeded.",
        examples=[True],
    )
    error: Optional[str] = Field(
        default=None,
        description="Top-level error message if the run failed.",
    )
