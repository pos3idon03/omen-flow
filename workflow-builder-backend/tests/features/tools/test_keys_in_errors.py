"""The key of a custom MCP server stands in its address, and the address stands in errors. Nobody gets to read it."""

import logging

import httpx
import pytest
from langchain_core.tools import StructuredTool, ToolException

from app.features.tools.loaders import mcp
from app.graph.nodes.agent_node.tool_execution import execute_tool_calls

KEY = "s3cret key/+1"
FORMS = [KEY, "s3cret%20key", "s3cret%20key/+1", "s3cret%20key%2F%2B1", "typed-in-the-url", "pa55"]
URL = "https://me:pa55@mcp.example/mcp?token=typed-in-the-url"


def refused(url: str, groups: int) -> Exception:
    """As httpx reports it. The MCP library puts it into groups."""
    request = httpx.Request("POST", url)
    error = httpx.HTTPStatusError(
        f"Client error '401 Unauthorized' for url '{request.url}' ({url})", request=request, response=httpx.Response(401),
    )
    for _ in range(groups):
        error = ExceptionGroup("unhandled errors in a TaskGroup", [error])
    return error


@pytest.fixture(params=[0, 1, 2])
def server(request, monkeypatch, fake_db, caplog):
    """A custom server that refuses. With ``loads`` it only refuses the call of its tool."""
    state = {"loads": False, "error": None}

    class Client:
        def __init__(self, connections):
            [self.url] = [c["url"] for c in connections.values()]

        async def get_tools(self):
            async def run(q: str = "") -> str:
                raise state["error"] or refused(self.url, request.param)

            if not state["loads"]:
                raise refused(self.url, request.param)
            return [StructuredTool.from_function(coroutine=run, name="ask", description="ask")]

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient", Client)
    monkeypatch.setattr(mcp, "MCP_TOOL_LOAD_RETRY_DELAY", 0)
    monkeypatch.setattr(mcp.asyncio, "sleep", _at_once)
    fake_db.seed("tools", {"id": "t", "name": "CRM", "tool_type": "mcp", "url": URL, "api_key": KEY,
                           "auth_method": "api_key_query"})
    caplog.set_level(logging.DEBUG)
    return state


async def _at_once(_):
    return None


def clean(*texts: str) -> None:
    for text in texts:
        assert not [form for form in FORMS if form in text], text


async def test_loading_does_not_show_it(server, caplog):
    assert await mcp.load_mcp_tool({"name": "CRM", "url": URL, "api_key": KEY}, user_id="") is None
    clean(caplog.text)
    assert "401 Unauthorized" in caplog.text


async def test_the_test_of_a_tool_does_not_show_it(client, server, caplog):
    body = (await client.post("/tools/t/test")).json()
    clean(str(body), caplog.text)
    assert body["success"] is False and "401 Unauthorized" in body["message"]
    body = (await client.post("/tools/t/test", json={"api_key": "0ther-key"})).json()
    assert "0ther-key" not in str(body) + caplog.text


@pytest.mark.parametrize("loads", [True, False])
async def test_the_page_of_tool_instructions_does_not_show_it(client, server, caplog, loads):
    server["loads"] = loads
    texts = [
        (await client.get("/tools/t/instructions/mcp-tools")).text,
        (await client.get("/tools/t/instructions/mcp-tools/ask/schema")).text,
        (await client.post("/tools/t/instructions/mcp-tools/invoke", json={"tool_name": "ask", "input_data": {}})).text,
    ]
    clean(*texts, caplog.text)
    assert "401 Unauthorized" in texts[2]


async def test_a_run_does_not_show_it(server, caplog):
    server["loads"] = True
    [tool] = await mcp.load_mcp_tool({"name": "CRM", "url": URL, "api_key": KEY}, user_id="")
    call = {"name": "ask", "args": {}, "id": "c1", "type": "tool_call"}
    [message] = await execute_tool_calls([call], {"ask": tool}, "Mailer")
    clean(message.content, caplog.text)
    assert "401 Unauthorized" in message.content and message.additional_kwargs["error_category"] == "auth_failure"


async def test_the_rest_of_the_error_stays(server, caplog):
    assert await mcp.load_mcp_tool({"name": "CRM", "url": "https://mcp.example/mcp?v=1", "api_key": KEY}, user_id="") is None
    assert "401 Unauthorized" in caplog.text and "https://mcp.example/mcp?***" in caplog.text


async def test_what_a_tool_says_itself_stays(server):
    server.update(loads=True, error=ToolException("No such customer"))
    [tool] = await mcp.load_mcp_tool({"name": "CRM", "url": URL, "api_key": KEY}, user_id="")
    with pytest.raises(ToolException, match="^No such customer$"):
        await tool.ainvoke({})


def test_the_library_does_not_log_addresses():
    mcp.get_logger("x")
    assert not logging.getLogger("mcp.client.streamable_http").isEnabledFor(logging.ERROR)
