"""Request/Response DTOs for the tool instructions creator endpoints."""

from typing import Any, Optional

from pydantic import BaseModel, Field


class McpToolInfo(BaseModel):
    """Lightweight descriptor of an available MCP tool."""

    name: str = Field(
        description="Unique name of the MCP tool.",
        examples=["google_calendar_list_events"],
    )
    description: str = Field(
        description="Human-readable summary of what the tool does.",
        examples=["List upcoming events from Google Calendar."],
    )


class ListMcpToolsResponse(BaseModel):
    """List of all MCP tools available in the current integration."""

    tools: list[McpToolInfo] = Field(
        description="Available MCP tool descriptors.",
    )


class ToolSchemaResponse(BaseModel):
    """Full schema information for a single MCP tool."""

    tool_name: str = Field(
        description="Name of the MCP tool.",
        examples=["google_calendar_list_events"],
    )
    input_schema: dict[str, Any] = Field(
        description="JSON Schema object describing the tool's input parameters. Contains 'type', 'properties', and optionally 'required'.",
        examples=[{"type": "object", "properties": {"calendar_id": {"type": "string"}}, "required": ["calendar_id"]}],
    )
    description: str = Field(
        description="Human-readable summary of what the tool does.",
        examples=["List upcoming events from Google Calendar."],
    )


class InvokeMcpToolRequest(BaseModel):
    """Invoke an MCP tool with the given input data."""

    tool_name: str = Field(
        description="Name of the MCP tool to invoke.",
        examples=["google_calendar_list_events"],
    )
    input_data: dict[str, Any] = Field(
        default_factory=dict,
        description="Input arguments matching the tool's input schema.",
        examples=[{"calendar_id": "primary", "max_results": 10}],
    )


class InvokeMcpToolResponse(BaseModel):
    """Result of invoking an MCP tool."""

    success: bool = Field(
        description="Whether the tool invocation completed without error.",
        examples=[True],
    )
    result: Any = Field(
        default=None,
        description="Raw result returned by the tool (type varies per tool).",
    )
    error: Optional[str] = Field(
        default=None,
        description="Error message if the invocation failed.",
        examples=["Authentication token expired"],
    )


class PrettifyRequest(BaseModel):
    """Request to format raw tool output into polished instruction text."""

    raw_text: str = Field(
        description="Raw tool output or unformatted instruction text to prettify.",
        examples=["step1: call api step2: parse result step3: return"],
    )
    tools_info: list[McpToolInfo] = Field(
        default_factory=list,
        description="Available tools context to help the LLM produce accurate instructions.",
    )


class PrettifyResponse(BaseModel):
    """Prettified instruction text produced by the LLM."""

    formatted_text: str = Field(
        description="Cleaned-up, well-structured instruction text.",
        examples=["1. Call the API endpoint.\n2. Parse the JSON result.\n3. Return the formatted data."],
    )
