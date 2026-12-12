"""Every call to the sandbox service carries the key it asks for."""

import json
import shlex

import httpx
import pytest

from app.features.tools import sandbox_tool
from app.features.tools.code_executor import CodeExecutor

KEY = "made-up-sandbox-key"


@pytest.fixture
def sandbox_calls(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """A stand-in for the sandbox service that records what it is asked."""
    calls: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/sessions":
            return httpx.Response(201, json={"session_id": "s1"})
        if request.url.path.endswith("/read-binary"):
            return httpx.Response(404)
        return httpx.Response(200, json={
            "stdout": "ok", "stderr": "", "exit_code": 0, "timed_out": False,
            "path": "a.txt", "bytes_written": 1, "content": "x",
        })

    transport = httpx.MockTransport(answer)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real_client(**{**kwargs, "transport": transport}),
    )
    monkeypatch.setattr(sandbox_tool, "SANDBOX_API_KEY", KEY)
    return calls


async def test_the_tools_send_the_key(sandbox_calls):
    tools, session = sandbox_tool.create_sandbox_tools()
    by_name = {t.name: t for t in tools}

    await by_name["sandbox_run_command"].ainvoke({"command": "ls"})
    await by_name["sandbox_write_file"].ainvoke({"path": "a.txt", "content": "x"})
    await by_name["sandbox_read_file"].ainvoke({"path": "a.txt"})
    await by_name["sandbox_export_file"].ainvoke({"path": "a.txt"})
    await session.cleanup()

    assert [(c.method, c.url.path) for c in sandbox_calls] == [
        ("POST", "/sessions"),
        ("POST", "/sessions/s1/exec"),
        ("POST", "/sessions/s1/files/write"),
        ("GET", "/sessions/s1/files/read"),
        ("GET", "/sessions/s1/files/read-binary"),
        ("DELETE", "/sessions/s1"),
    ]
    assert {c.headers.get("x-sandbox-api-key") for c in sandbox_calls} == {KEY}


async def test_the_code_node_sends_the_key(sandbox_calls):
    executor = CodeExecutor()

    await executor.setup(allowed_packages=["numpy"])
    await executor.execute_code("print(1)")
    await executor.cleanup()

    assert [c.url.path for c in sandbox_calls] == [
        "/sessions",
        "/sessions/s1/exec",
        "/sessions/s1/files/write",
        "/sessions/s1/exec",
        "/sessions/s1",
    ]
    assert {c.headers.get("x-sandbox-api-key") for c in sandbox_calls} == {KEY}


async def test_the_key_is_not_logged(sandbox_calls, caplog):
    caplog.set_level("DEBUG")
    tools, session = sandbox_tool.create_sandbox_tools()

    await tools[0].ainvoke({"command": "ls"})
    await session.cleanup()

    assert sandbox_calls
    assert KEY not in caplog.text


async def test_package_names_are_quoted(sandbox_calls):
    await CodeExecutor().setup(allowed_packages=["pandas>=2", "x; touch pwned"])

    [install] = [c for c in sandbox_calls if c.url.path.endswith("/exec")]
    words = shlex.split(json.loads(install.content)["command"])
    assert words[-3:] == ["pandas>=2", "x; touch pwned", "2>&1"]
