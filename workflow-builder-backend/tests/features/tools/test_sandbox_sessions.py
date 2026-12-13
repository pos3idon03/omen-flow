"""Every conversation has a sandbox of its own, although all people share the tools of a compiled workflow."""

import asyncio
import base64
import contextvars
import itertools
import re
from pathlib import Path

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import START, MessagesState, StateGraph

from app.dal import storage_dal
from app.features.tools import code_executor, sandbox_tool
from app.graph.nodes import code_exec_agent


TOO_LARGE = "x" * 60
CUT = "[Cut here: this is only the beginning of 900000 bytes]"


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """A stand-in for the sandbox service. Holds the sessions that live, and what was last written there."""
    files: dict[str, str] = {}
    ran = {"stdout": f"1\n{CUT}", "stderr": "", "exit_code": 0, "timed_out": False, "truncated": True}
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
        if TOO_LARGE in files[session] and request.url.path.endswith("/read-binary"):
            return httpx.Response(413, json={"detail": "more than 50 MB"})
        if request.url.path.endswith("/exec"):
            return httpx.Response(200, json=ran)
        if not files[session]:
            return httpx.Response(404, json={"detail": "File not found: a.txt"})
        encoded = base64.b64encode(files[session].encode()).decode()
        return httpx.Response(200, json={"path": "a.txt", "content": files[session], "content_base64": encoded})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real_client(**{**kwargs, "transport": httpx.MockTransport(answer)}),
    )
    return files


def start():
    """As a new process. What it gives uses a tool in a conversation, in a graph that all conversations share."""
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


@pytest.fixture
def use():
    return start()


async def test_a_conversation_does_not_see_the_files_of_another(service, use):
    await use("anna", "write_file", path="a.txt", content="secret of Anna")

    assert (await use("ben", "read_file", path="a.txt")).endswith("File not found: /workspace/a.txt")
    assert "secret of Anna" in await use("anna", "read_file", path="a.txt")
    assert len(service) == 2


async def test_a_sandbox_that_has_expired_is_replaced(service, use):
    await use("anna", "write_file", path="a.txt", content="old")
    service.clear()

    said = await use("anna", "write_file", path="a.txt", content="new")
    assert "new and empty sandbox" in said and "they are gone" in said and "Wrote 1 bytes to /workspace/a.txt" in said
    assert "new" in await use("anna", "read_file", path="a.txt")
    assert "gone" not in await use("anna", "read_file", path="a.txt"), "it is told once"


@pytest.mark.parametrize("tool", ["read_file", "export_file"])
async def test_the_file_that_went_with_the_sandbox_is_not_just_missing(service, use, tool):
    await use("anna", "write_file", path="a.txt", content="old")
    service.clear()
    said = await use("anna", tool, path="a.txt")
    assert "they are gone" in said and "File not found" in said


@pytest.mark.parametrize("tool,args", [
    ("run_command", {"command": "ls"}), ("write_file", {"path": "b.txt", "content": "x"}),
    ("read_file", {"path": "a.txt"}), ("export_file", {"path": "a.txt"}),
])
async def test_after_a_restart_of_the_worker_the_agent_is_told_too(service, tool, args):
    """A new process does not know that the conversation had a sandbox, so it says it at the first use."""
    await start()("anna", "write_file", path="a.txt", content="old")
    restarted = start()
    assert "they are gone" in await restarted("anna", tool, **args)
    assert "gone" not in await restarted("anna", tool, **args), "it is told once"


FIRST_CALLS = [
    ("run_command", {"command": "ls"}), ("write_file", {"path": "b.txt", "content": "x"}),
    ("read_file", {"path": "secret.txt"}), ("export_file", {"path": "secret.txt"}),
]


@pytest.mark.parametrize("failure", [500, 413, httpx.ReadTimeout("")], ids=["500", "413", "no answer"])
@pytest.mark.parametrize("tool,args", FIRST_CALLS)
async def test_a_first_call_that_fails_tells_it_too(service, use, monkeypatch, caplog, tool, args, failure):
    """Else the agent looks for files that are gone. No log names the file."""
    client = type(httpx.AsyncClient())  # the fixture put a function in its place
    real_request = client.request

    async def fails(self, method, url, **kwargs):
        if url.endswith("/sessions"):
            return await real_request(self, method, url, **kwargs)
        if isinstance(failure, Exception):
            raise failure
        return httpx.Response(failure, json={"detail": "Cannot read secret.txt"}, request=httpx.Request(method, url))

    monkeypatch.setattr(client, "request", fails)
    said = await use("anna", tool, **args)
    assert said.startswith("[A new and empty sandbox") and len(said.partition("]\n")[2]) > 10
    assert "they are gone" not in await use("anna", tool, **args), "it is told once"
    assert "secret.txt" not in caplog.text


@pytest.mark.parametrize("failure", [504, httpx.ReadTimeout("")], ids=["the service gave up", "no answer"])
async def test_a_file_that_took_too_long_to_write_is_told_in_words(service, use, monkeypatch, failure):
    waited = []

    async def slow(self, method, url, **kwargs):
        waited.append(self.timeout.read)
        if isinstance(failure, Exception):
            raise failure
        return httpx.Response(failure, request=httpx.Request(method, url))

    await use("anna", "read_file", path="a.txt")
    monkeypatch.setattr(type(httpx.AsyncClient()), "request", slow)
    said = await use("anna", "write_file", path="a.txt", content="x")
    assert "took too long" in said and "/workspace/a.txt" in said and waited == [60], "the service itself takes up to 50"


async def test_an_export_goes_to_its_conversation_and_not_into_the_shared_folder(monkeypatch, service, use, tmp_path, caplog):
    async def upload(data, name, content_type, folder):
        paths.append(storage_dal._build_storage_path(name, folder))
        return {"signed_url": "https://files.example/a"}

    paths = []
    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path))
    monkeypatch.setattr(storage_dal, "upload_file", upload)
    caplog.set_level("INFO")
    (tmp_path / "a.txt").write_text("of somebody else")
    await use("anna", "write_file", path="a.txt", content="mine")
    assert await use("anna", "export_file", path="a.txt") == "[a.txt](https://files.example/a)"
    assert paths[0].startswith("agent-outputs/anna/sandbox/")
    assert "Exported" in caplog.text and "a.txt" not in caplog.text
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt"] and (tmp_path / "a.txt").read_text() == "of somebody else"


async def test_a_file_that_is_too_large_is_told_with_the_limit(service, use):
    await use("anna", "write_file", path="a.txt", content=TOO_LARGE)
    said = await use("anna", "export_file", path="a.txt")
    assert "too large" in said and "50 MB" in said and "smaller" in said


async def test_the_agent_sees_that_an_output_was_cut(service, use):
    assert CUT in await use("anna", "run_command", command="seq 900000")


async def test_a_slow_start_holds_up_no_other_conversation(monkeypatch):
    started, go_on = asyncio.Event(), asyncio.Event()
    made = []

    async def answer(request: httpx.Request) -> httpx.Response:
        made.append(conversation.get())
        if conversation.get() == "anna":
            started.set()
            await go_on.wait()
        return httpx.Response(201, json={"session_id": conversation.get()})

    conversation = contextvars.ContextVar("conversation")
    monkeypatch.setattr(sandbox_tool, "current_thread", conversation.get)
    monkeypatch.setattr(sandbox_tool, "sandbox_client", lambda timeout: httpx.AsyncClient(
        transport=httpx.MockTransport(answer)))
    session = sandbox_tool.SandboxSession()

    def ask(name: str) -> asyncio.Task:
        context = contextvars.copy_context()
        context.run(conversation.set, name)
        return asyncio.create_task(session.ensure_session(), context=context)

    anna = [ask("anna"), ask("anna")]
    await started.wait()
    assert await asyncio.wait_for(ask("ben"), 5) == "ben"
    go_on.set()
    assert await asyncio.gather(*anna) == ["anna", "anna"]
    assert made == ["anna", "ben"], "two calls of one conversation share its sandbox"


# -- what is in it ------------------------------------------------------------------------


@pytest.mark.parametrize("network,has_it", [(None, False), ("none", False), ("", False), ("bridge", True)])
async def test_the_agent_knows_what_is_there_and_if_it_can_load_more(monkeypatch, network, has_it):
    monkeypatch.delenv("SANDBOX_NETWORK", raising=False)
    if network is not None:
        monkeypatch.setenv("SANDBOX_NETWORK", network)
    description = sandbox_tool.create_sandbox_tools()[0][0].description
    dockerfile = Path(__file__).resolve().parents[4] / "sandbox-service/Dockerfile.sandbox"
    installed = re.findall(r"([\w-]+)==", dockerfile.read_text())
    assert installed and [name for name in installed if name not in description] == []
    assert ("can reach the internet" in description, "nothing can be downloaded" in description) == (has_it, not has_it)


@pytest.mark.parametrize("exit_code", [0, 1])
async def test_a_package_that_cannot_be_installed_is_told_to_the_agent(monkeypatch, exit_code):
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"session_id": "s1", "stdout": "no", "stderr": "", "exit_code": exit_code})

    class Model:
        async def ainvoke(self, messages):
            asked.append(messages[0].content)
            return AIMessage(content="done")

    asked = []
    for module in (sandbox_tool, code_executor):
        monkeypatch.setattr(module, "sandbox_client", lambda timeout: httpx.AsyncClient(
            transport=httpx.MockTransport(answer)))
    await code_exec_agent.run_code_exec(
        messages=[], system_prompt="You count.", llm=Model(), node_name="n",
        code_exec_config={"allowed_packages": ["seaborn"]},
    )
    assert "pandas" in asked[0] and asked[0].startswith("You count.")
    assert ("could not be installed: seaborn" in asked[0]) == (exit_code == 1)
