"""The connection test of the built-in tools."""

import pytest

from app.features.tools import tool_tester
from app.features.tools.loaders import mcp as mcp_loader
from app.features.tools.loaders.mcp import REMOTE_MCP_SERVERS


@pytest.fixture
def connections(monkeypatch):
    """The connections that were opened. The client itself is the real class."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    opened = []

    async def get_tools(self, **_kwargs):
        opened.append(self.connections)
        return []

    monkeypatch.setattr(MultiServerMCPClient, "get_tools", get_tools)
    return opened


@pytest.mark.parametrize("key", sorted(REMOTE_MCP_SERVERS))
async def test_every_bundled_mcp_service_is_tested_with_the_internal_key(
    key, connections, monkeypatch,
):
    monkeypatch.setattr(mcp_loader, "MCP_INTERNAL_API_KEY", "internal")

    result = await tool_tester._dispatch_builtin_test(f"{key}_toolkit", "")

    assert result["success"], result["message"]
    assert connections[0][key]["url"] == REMOTE_MCP_SERVERS[key]
    assert connections[0][key]["headers"] == {"x-mcp-api-key": "internal"}


async def test_a_service_that_is_down_is_reported(monkeypatch):
    from langchain_mcp_adapters.client import MultiServerMCPClient

    async def refuse(self, **_kwargs):
        raise ConnectionError("refused")

    monkeypatch.setattr(MultiServerMCPClient, "get_tools", refuse)

    result = await tool_tester._dispatch_builtin_test("excel_toolkit", "")

    assert result["success"] is False
    assert "refused" in result["message"]


async def test_download_links_need_no_connection():
    result = await tool_tester._dispatch_builtin_test("file_download_toolkit", "")
    assert result["success"]
