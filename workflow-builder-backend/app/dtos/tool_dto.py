"""Request/Response DTOs for tool management endpoints."""

import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.enums import AuthMethod, ToolType, TransportType


class CreateToolRequest(BaseModel):
    """Register a new external tool."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Human-readable tool name",
        examples=["GitHub Issue Creator"],
    )
    description: str = Field(
        "",
        description="Short explanation of what the tool does",
        examples=["Creates GitHub issues via the REST API"],
    )
    instructions: str = Field(
        "",
        description="System-level instructions the LLM receives when this tool is available",
    )
    source_tool: Optional[str] = Field(
        None,
        description="Identifier of the upstream tool this wraps (e.g. a built-in toolkit key)",
        examples=["word_toolkit"],
    )
    url: Optional[str] = Field(
        None,
        description="Base URL of the tool server",
        examples=["https://tools.example.com/github"],
    )
    api_key: Optional[str] = Field(
        None,
        description="Secret API key or bearer token for authenticating with the tool server",
    )
    transport: TransportType = Field(
        TransportType.HTTP,
        description="Transport protocol. Allowed values: 'http', 'grpc'",
    )
    tool_type: ToolType = Field(
        ToolType.MCP,
        description="Tool integration type. Allowed values: 'mcp', 'langchain'",
    )
    auth_method: AuthMethod = Field(
        AuthMethod.BEARER,
        description="Authentication method. Allowed values: 'none', 'bearer', 'api_key_query'",
    )
    deep_agents: bool = Field(
        False,
        description="Whether a deep agent's plan may give this tool to a step",
    )


class UpdateToolRequest(BaseModel):
    """Partial update for an existing tool. Only supplied fields are changed."""

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="New tool name",
        examples=["GitHub Issue Creator v2"],
    )
    description: Optional[str] = Field(
        None,
        description="Updated tool description",
    )
    instructions: Optional[str] = Field(
        None,
        description="Updated system-level instructions for the LLM",
    )
    source_tool: Optional[str] = Field(
        None,
        description="Updated upstream tool identifier",
    )
    url: Optional[str] = Field(
        None,
        description="Updated base URL of the tool server",
        examples=["https://tools.example.com/github-v2"],
    )
    api_key: Optional[str] = Field(
        None,
        description="Replacement API key or bearer token",
    )
    transport: Optional[TransportType] = Field(
        None,
        description="Transport protocol. Allowed values: 'http', 'grpc'",
    )
    tool_type: Optional[ToolType] = Field(
        None,
        description="Tool integration type. Allowed values: 'mcp', 'langchain'",
    )
    auth_method: Optional[AuthMethod] = Field(
        None,
        description="Authentication method. Allowed values: 'none', 'bearer', 'api_key_query'",
    )
    deep_agents: Optional[bool] = Field(
        None,
        description="Whether a deep agent's plan may give this tool to a step",
    )
    change_summary: Optional[str] = Field(
        None,
        exclude=True,
        description="Internal-only note describing the change; excluded from serialisation",
    )


class ToolResponse(BaseModel):
    """Full tool record returned by read endpoints."""

    id: uuid.UUID = Field(
        ...,
        description="Unique tool identifier",
        examples=["a1b2c3d4-5678-9abc-def0-1234567890ab"],
    )
    name: str = Field(..., description="Tool name")
    description: str = Field(..., description="Tool description")
    instructions: str = Field(..., description="System-level instructions for the LLM")
    source_tool: Optional[str] = Field(
        None,
        description="Upstream tool identifier, if any",
    )
    url: Optional[str] = Field(
        None,
        description="Base URL of the tool server",
    )
    has_api_key: bool = Field(
        ...,
        description="Whether an API key is configured (key itself is never returned)",
    )
    transport: TransportType = Field(
        ...,
        description="Transport protocol. Allowed values: 'http', 'grpc'",
    )
    tool_type: ToolType = Field(
        ...,
        description="Tool integration type. Allowed values: 'mcp', 'langchain'",
    )
    is_builtin: bool = Field(
        ...,
        description="True for system-provided tools that cannot be deleted",
    )
    auth_method: AuthMethod = Field(
        ...,
        description="Authentication method. Allowed values: 'none', 'bearer', 'api_key_query'",
    )
    deep_agents: bool = Field(
        ...,
        description="Whether a deep agent's plan may give this tool to a step",
    )


class ToolListResponse(BaseModel):
    """Paginated list of tools."""

    tools: list[ToolResponse] = Field(..., description="List of tool records")
    total: int = Field(..., description="Total number of tools matching the query")


class TestToolRequest(BaseModel):
    """Test connectivity to a tool server."""

    api_key: Optional[str] = Field(
        None,
        description="Override API key to use for the test (uses stored key if omitted)",
    )


class TestToolResponse(BaseModel):
    """Result of a tool connectivity test."""

    success: bool = Field(..., description="Whether the tool server responded successfully")
    message: str = Field(
        ...,
        description="Human-readable result summary",
        examples=["Connection successful — 3 tools discovered"],
    )
    details: dict[str, Any] = Field(
        default_factory=dict,
        description="Extra diagnostics (e.g. discovered tool names, latency_ms, error trace)",
    )
