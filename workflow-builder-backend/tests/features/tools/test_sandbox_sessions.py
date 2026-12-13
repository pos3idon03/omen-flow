"""Every conversation has a sandbox of its own, although all people share the tools of a compiled workflow."""

import itertools

import httpx
import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.graph import START, MessagesState, StateGraph

from app.features.tools import sandbox_tool


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """A stand-in for the sandbox service. Holds the sessions that live, and what was last written there."""
    files: dict[str, str] = {}
    numbers = itertools.count(1)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sessions":
            files[session := f"s{next(numbers)}"] = ""
            return httpx.Response(201, json={"session_id": session})
        session = request.url.path.split("/")[2]
        if session not in files:
            return httpx.Response(404, json={"detail": f"Session '{session}' not found"})
        if request.url.path.endswith("/write"):
            files[session] = request.content.decode()
            return httpx.Response(200, json={"path": "a.txt", "bytes_written": 1})
        if not files[session]:
            return httpx.Response(404, json={"detail": "File not found: a.txt"})
        return httpx.Response(200, json={"path": "a.txt", "content": files[session]})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real_client(**{**kwargs, "transport": httpx.MockTransport(answer)}),
    )
    return files


@pytest.fixture
def use():
    """Uses a tool in a conversation, in a graph that all conversations share."""
    tools = {t.name: t for t in sandbox_tool.create_sandbox_tools()[0]}

    async def step(state: MessagesState, config: RunnableConfig) -> dict:
        wanted = config["configurable"]["wanted"]
        said = await tools[wanted[0]].ainvoke(wanted[1])
        return {"messages": [("ai", said)]}

    graph = StateGraph(MessagesState).add_node("step", step).add_edge(START, "step").compile()

    async def run(thread: str, tool: str, **args: str) -> str:
        config = {"configurable": {"thread_id": thread, "wanted": (f"sandbox_{tool}", args)}}
        return (await graph.ainvoke({"messages": []}, config))["messages"][-1].content

    return run


async def test_a_conversation_does_not_see_the_files_of_another(service, use):
    await use("anna", "write_file", path="a.txt", content="secret of Anna")

    assert await use("ben", "read_file", path="a.txt") == "File not found: /workspace/a.txt"
    assert "secret of Anna" in await use("anna", "read_file", path="a.txt")
    assert len(service) == 2


async def test_a_sandbox_that_has_expired_is_replaced(service, use):
    await use("anna", "write_file", path="a.txt", content="old")
    service.clear()

    assert await use("anna", "write_file", path="a.txt", content="new") == "Wrote 1 bytes to /workspace/a.txt"
    assert "new" in await use("anna", "read_file", path="a.txt")
