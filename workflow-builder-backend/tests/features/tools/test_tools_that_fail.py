"""A tool that is slow, down or answers nonsense: the agent is told what happened, the other tools go on, nothing runs twice."""

import asyncio
import socket
import time

import httpx
import pytest
from langchain_core.tools import StructuredTool

from app.dal import logger_activity_dal
from app.features.tools.loaders import mcp
from app.graph.nodes.agent_node.tool_execution import execute_tool_calls

IN_A_RUN = {"workflow_id": "wf-1", "workflow_name": "W", "thread_id": "t-1", "node_name": "agent"}


@pytest.fixture
def use(fake_db):
    """Let an agent call each of these tools once. A tool is a coroutine function; returns the texts that the agent gets."""
    async def go(*tools, **options) -> list[str]:
        known = {f.__name__: StructuredTool.from_function(coroutine=f, name=f.__name__, description="d") for f in tools}
        calls = [{"name": name, "args": {"q": "x"}, "id": f"c-{i}", "type": "tool_call"} for i, name in enumerate(known)]
        answers = await execute_tool_calls(calls, known, "agent", activity_context=IN_A_RUN, **options)
        assert [a.tool_call_id for a in answers] == [c["id"] for c in calls]
        return [a.content for a in answers]

    return go


async def works(q: str) -> str:
    return "found"


async def never(q: str) -> str:
    await asyncio.Event().wait()


async def refuses(q: str) -> str:
    raise ConnectionError("refused")


@pytest.mark.parametrize("at_once", [True, False])
async def test_one_that_fails_or_hangs_holds_up_no_other(use, at_once):
    begun = time.monotonic()
    first, slow, down, last = await use(works, never, refuses, _named(works, "last"), tool_timeout=0.05, parallel_tool_calls=at_once)
    assert first == last == "found" and time.monotonic() - begun < 5
    assert "timed out" in slow and down.startswith("Error executing 'refuses'")


def _named(function, name):
    async def copy(q: str) -> str:
        return await function(q)

    copy.__name__ = name
    return copy


@pytest.mark.parametrize("value,expected", [
    (None, "None"), ("", "returned empty result"), (" \n", "returned empty result"), ({"a": [1]}, "{'a': [1]}"), (0, "0"), ("Γειά 😀", "Γειά 😀"),
])
async def test_whatever_it_answers_is_a_text(use, value, expected):
    async def odd(q: str):
        return value

    assert expected in (await use(odd))[0]


@pytest.mark.parametrize("length,cut", [(99, False), (100, False), (101, True)])
async def test_a_long_answer_says_that_it_was_cut(use, length, cut):
    async def long(q: str) -> str:
        return "x" * length

    [text] = await use(long, max_tool_result_chars=100)
    assert text.startswith("x" * min(length, 100)) and (f"truncated from {length}" in text) is cut


async def test_a_tool_that_does_not_exist_and_one_without_its_arguments():
    known = {"works": StructuredTool.from_function(coroutine=works, name="works", description="d")}
    calls = [{"name": n, "args": {}, "id": n, "type": "tool_call"} for n in ("made_up", "works")]
    unknown, empty = await execute_tool_calls(calls, known, "agent")
    assert "not found" in unknown.content and "q (string)" in empty.content


@pytest.mark.parametrize("broken", ["tool_called", "tool_completed"])
async def test_a_log_that_is_down_does_not_make_a_done_action_fail(use, monkeypatch, broken):
    """The agent would do it again."""
    done, failed = [], []

    async def send(q: str) -> str:
        done.append(q)
        return "sent"

    real = logger_activity_dal.create_activity

    async def down(data):
        if data["event_type"] == broken:
            failed.append(1)
            raise ConnectionError("database")
        return await real(data)

    monkeypatch.setattr(logger_activity_dal, "create_activity", down)
    assert await use(send) == ["sent"] and done == ["x"] and failed


async def test_a_stop_ends_the_tool(use):
    begun, ended = asyncio.Event(), []

    async def long(q: str) -> str:
        begun.set()
        try:
            await asyncio.Event().wait()
        finally:
            ended.append(1)

    task = asyncio.create_task(use(long))
    await begun.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ended == [1]


async def test_a_service_that_is_not_found_at_first_gives_its_tools(monkeypatch):
    """While it restarts, Docker says that nobody knows its name."""
    async def make(filename: str) -> str:
        return "made"

    tries: list[int] = []

    class Client:
        def __init__(self, connections):
            pass

        async def get_tools(self):
            tries.append(1)
            if len(tries) == 1:
                error = httpx.ConnectError("x")
                error.__cause__ = socket.gaierror(-3, "Temporary failure in name resolution")
                raise ExceptionGroup("x", [error])
            return [StructuredTool.from_function(coroutine=make, name="make", description="d")]

    async def no_wait(seconds):
        pass

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient", Client)
    monkeypatch.setattr(mcp.asyncio, "sleep", no_wait)
    assert [tool.name for tool in await mcp.load_excel_toolkit({})] == ["excel_make"] and len(tries) == 2
