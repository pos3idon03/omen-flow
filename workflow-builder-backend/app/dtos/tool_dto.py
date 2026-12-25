"""Request/Response DTOs for tool management endpoints."""

import uuid
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.models.enums import AuthMethod, ToolType, TransportType

Command = Literal["uvx", "npx"]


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
        description="Transport protocol. Allowed values: 'http' (streamable HTTP), 'sse', 'stdio' (a command that the runner service starts)",
    )
    tool_type: ToolType = Field(
        ToolType.MCP,
        description="Tool integration type. Allowed values: 'mcp', 'langchain'",
    )
    auth_method: AuthMethod = Field(
        AuthMethod.BEARER,
        description="Authentication method. Allowed values: 'none', 'bearer', 'api_key_query', 'oauth' (each person connects an account). 'composio' is only read: a connected app",
    )
    deep_agents: bool = Field(
        False,
        description="Whether a deep agent's plan may give this tool to a step",
    )
    command: Optional[Command] = Field(
        None,
        description="What starts a 'stdio' server. Allowed values: 'uvx', 'npx'",
    )
    args: list[str] = Field(
        default_factory=list,
        description="Arguments of the command of a 'stdio' server",
        examples=[["alpaca-mcp-server"]],
    )
    env: dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables of a 'stdio' server (values are never returned)",
    )
    headers: dict[str, str] = Field(
        default_factory=dict,
        description="Headers sent to an 'http' or 'sse' server (values are never returned)",
    )
    oauth_client_id: str = Field("", description="OAuth client ID. Empty: the app registers itself at the server")
    oauth_client_secret: str = Field("", description="OAuth client secret (never returned)")
    oauth_scopes: str = Field("", description="OAuth scopes, separated by spaces. Empty: those the server names")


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
        description="Transport protocol. Allowed values: 'http' (streamable HTTP), 'sse', 'stdio' (a command that the runner service starts)",
    )
    tool_type: Optional[ToolType] = Field(
        None,
        description="Tool integration type. Allowed values: 'mcp', 'langchain'",
    )
    auth_method: Optional[AuthMethod] = Field(
        None,
        description="Authentication method. Allowed values: 'none', 'bearer', 'api_key_query', 'oauth' (each person connects an account). 'composio' is only read: a connected app",
    )
    deep_agents: Optional[bool] = Field(
        None,
        description="Whether a deep agent's plan may give this tool to a step",
    )
    command: Optional[Command] = Field(
        None,
        description="What starts a 'stdio' server. Allowed values: 'uvx', 'npx'",
    )
    args: Optional[list[str]] = Field(
        None,
        description="Arguments of the command of a 'stdio' server",
    )
    env: Optional[dict[str, Optional[str]]] = Field(
        None,
        description="All environment variables of a 'stdio' server. null for a name keeps its saved value",
    )
    headers: Optional[dict[str, Optional[str]]] = Field(
        None,
        description="All headers sent to an 'http' or 'sse' server. null for a name keeps its saved value",
    )
    oauth_client_id: Optional[str] = Field(None, description="OAuth client ID. Empty: the app registers itself at the server")
    oauth_client_secret: Optional[str] = Field(None, description='OAuth client secret (never returned). "" removes it')
    oauth_scopes: Optional[str] = Field(None, description="OAuth scopes, separated by spaces")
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
        description="Transport protocol. Allowed values: 'http' (streamable HTTP), 'sse', 'stdio' (a command that the runner service starts)",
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
        description="Authentication method. Allowed values: 'none', 'bearer', 'api_key_query', 'oauth' (each person connects an account). 'composio' is only read: a connected app",
    )
    deep_agents: bool = Field(
        ...,
        description="Whether a deep agent's plan may give this tool to a step",
    )
    command: Optional[str] = Field(None, description="What starts a 'stdio' server")
    args: list[str] = Field(default_factory=list, description="Arguments of that command")
    env_names: list[str] = Field(
        default_factory=list,
        description="Names of the saved environment variables (values are never returned)",
    )
    header_names: list[str] = Field(
        default_factory=list,
        description="Names of the saved headers (values are never returned)",
    )
    oauth_client_id: str = Field("", description="OAuth client ID that the builder entered")
    has_oauth_client_secret: bool = Field(False, description="Whether an OAuth client secret is saved (never returned)")
    oauth_scopes: str = Field("", description="OAuth scopes, separated by spaces")
    oauth_connected: bool = Field(False, description="Whether the current user has connected an account to this tool")


class OAuthStartRequest(BaseModel):
    app: Literal["builder", "chat"] = Field(..., description="Which page the provider sends the browser back to")


class OAuthStartResponse(BaseModel):
    authorization_url: str = Field(..., description="Where the browser signs in")


class OAuthFinishRequest(BaseModel):
    """What the provider gave the callback page: a code, or an error."""

    state: str = Field(..., min_length=1, max_length=200)
    code: Optional[str] = Field(None, max_length=4096)
    error: Optional[str] = Field(None, max_length=200)
    iss: Optional[str] = Field(None, max_length=500, description="The issuer that the provider gave the callback (RFC 9207)")


class OAuthFinishResponse(BaseModel):
    tool_id: str
    tool_name: str


class OAuthRedirectUris(BaseModel):
    builder: str
    chat: str


class OAuthConnection(BaseModel):
    tool_id: str
    tool_name: str
    connected: bool
    expires_at: Optional[str] = None


class OAuthConnectionsResponse(BaseModel):
    connections: list[OAuthConnection]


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
