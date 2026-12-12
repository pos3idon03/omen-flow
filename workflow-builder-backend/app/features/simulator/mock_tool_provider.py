"""Mock Tool Provider: returns deterministic responses for external tools during dry-run execution.

When execution_mode is 'dry_run', tools are replaced with mock versions
that return plausible response shapes so the agent can continue its
execution trajectory without hitting real APIs.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from langchain_core.tools import BaseTool, ToolException
from pydantic import Field

from app.utils.logger import get_logger

logger = get_logger(__name__)


MOCK_RESPONSES: dict[str, dict[str, Any]] = {
    # ── Search ───────────────────────────────────────────────────────
    "google_search": {
        "default": {"results": [{"title": "Mock Result", "link": "https://example.com", "snippet": "Mock search result snippet"}]},
    },
    "searxng_search": {
        "default": {"results": [{"title": "Mock Result", "url": "https://example.com", "content": "Mock search result content"}]},
    },
    "url_context": {
        "default": {"content": "Mock page content from URL", "title": "Mock Page", "url": "https://example.com"},
    },
    # ── Office / Documents ───────────────────────────────────────────────
    "excel_toolkit": {
        "default": {"status": "success", "message": "Excel operation completed"},
    },
    "word_toolkit": {
        "default": {"status": "success", "message": "Word operation completed"},
    },
    "powerpoint_toolkit": {
        "default": {"status": "success", "message": "PowerPoint operation completed"},
    },
    "pdf_toolkit": {
        "default": {"status": "success", "message": "PDF operation completed"},
    },
    "markitdown_toolkit": {
        "default": {"content": "# Mock Document\n\nMock converted content from document."},
    },
    # ── Code / Sandbox ───────────────────────────────────────────────────
    "code_execution": {
        "default": {"stdout": "Mock execution output", "stderr": "", "exit_code": 0},
    },
    "sandbox_toolkit": {
        "run_command": {"stdout": "Mock sandbox output", "stderr": "", "exit_code": 0},
        "write_file": {"status": "success", "path": "/workspace/mock_file.txt"},
        "read_file": {"content": "Mock file content", "path": "/workspace/mock_file.txt"},
        "export_file": {"download_link": "[mock_file.csv](https://storage.example.com/mock_file.csv?token=mock)", "filename": "mock_file.csv"},
        "default": {"stdout": "Mock sandbox output", "stderr": "", "exit_code": 0},
    },
    # ── Data / Utility ───────────────────────────────────────────────────
    "google_maps": {
        "default": {"results": [{"name": "Mock Place", "address": "123 Mock St", "rating": 4.5}]},
    },
    # ── Misc Toolkits ────────────────────────────────────────────────────
    "drawio_toolkit": {
        "default": {"status": "success", "diagram_id": "mock_diagram_{uid}"},
    },
    "file_download_toolkit": {
        "default": {"status": "success", "file_path": "/tmp/mock_download_{uid}"},
    },
}

_GENERIC_MOCK = {"status": "success", "message": "Mock tool operation completed successfully"}


def _resolve_uid(data: Any) -> Any:
    """Replace {uid} placeholders in mock response values."""
    uid = uuid.uuid4().hex[:12]
    if isinstance(data, str):
        return data.replace("{uid}", uid)
    if isinstance(data, dict):
        return {k: _resolve_uid(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_resolve_uid(item) for item in data]
    return data


def get_mock_response(source_tool: str, tool_name: str) -> dict[str, Any]:
    """Get a mock response for a specific tool.

    Looks up the source_tool category first, then tries to match the
    specific tool_name within that category. Falls back to "default"
    response for the category, then to a generic success.
    """
    category_mocks = MOCK_RESPONSES.get(source_tool, {})

    tool_name_lower = tool_name.lower()
    for key, response in category_mocks.items():
        if key != "default" and key in tool_name_lower:
            return _resolve_uid(response)

    if "default" in category_mocks:
        return _resolve_uid(category_mocks["default"])

    return _resolve_uid(_GENERIC_MOCK)


class MockTool(BaseTool):
    """A mock tool that returns predetermined responses without making real API calls."""

    name: str = "mock_tool"
    description: str = "Mock tool for dry-run testing"
    source_tool: str = Field(default="")
    original_name: str = Field(default="")

    def _run(self, *args: Any, **kwargs: Any) -> str:
        import json
        response = get_mock_response(self.source_tool, self.original_name)
        logger.debug(
            "MockTool '%s' (source=%s) returning mock response",
            self.original_name, self.source_tool,
        )
        return json.dumps(response)

    async def _arun(self, *args: Any, **kwargs: Any) -> str:
        return self._run(*args, **kwargs)


def create_mock_tools_for_source(source_tool: str) -> list[MockTool]:
    """Create a single umbrella mock tool standing in for a whole source_tool."""
    return [
        MockTool(
            name=source_tool,
            description=f"[DRY RUN] {source_tool}",
            source_tool=source_tool,
            original_name=source_tool,
        )
    ]


def create_mock_tool(original_tool: Any, source_tool: str) -> MockTool:
    """Create a mock version of an existing tool, preserving its name and description."""
    name = getattr(original_tool, "name", "unknown_tool")
    description = getattr(original_tool, "description", "Mock tool")
    args_schema = getattr(original_tool, "args_schema", None)

    mock = MockTool(
        name=name,
        description=f"[DRY RUN] {description}",
        source_tool=source_tool,
        original_name=name,
    )
    if args_schema:
        mock.args_schema = args_schema
    return mock


def wrap_tools_for_dry_run(
    tools: list[Any],
    tool_name_to_source: dict[str, str],
) -> list[Any]:
    """Replace all tools with their mock equivalents for dry-run execution.

    Args:
        tools: List of LangChain tool objects
        tool_name_to_source: Mapping from tool name to source_tool identifier

    Returns:
        List of MockTool objects with same names/schemas but mock responses
    """
    mock_tools: list[Any] = []
    for tool in tools:
        tool_name = getattr(tool, "name", "")
        source = tool_name_to_source.get(tool_name, "")
        mock_tools.append(create_mock_tool(tool, source))
    return mock_tools


class TraceCollector:
    """Collects tool call traces during execution for post-run evaluation."""

    def __init__(self) -> None:
        self.traces: list[dict[str, Any]] = []
        self._start_time = datetime.now(timezone.utc)

    def record_tool_call(
        self,
        tool_name: str,
        tool_args: dict[str, Any],
        tool_response: str,
        source_tool: str = "",
        latency_ms: float = 0.0,
    ) -> None:
        self.traces.append({
            "tool_name": tool_name,
            "tool_args": tool_args,
            "tool_response": tool_response,
            "source_tool": source_tool,
            "latency_ms": latency_ms,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sequence_index": len(self.traces),
        })

    def get_traces(self) -> list[dict[str, Any]]:
        return list(self.traces)

    def get_tool_call_sequence(self) -> list[str]:
        return [t["tool_name"] for t in self.traces]

    def get_tool_calls_by_name(self, tool_name: str) -> list[dict[str, Any]]:
        return [t for t in self.traces if t["tool_name"] == tool_name]
