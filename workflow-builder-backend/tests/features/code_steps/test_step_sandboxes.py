"""A step asks for a sandbox of the steps' pool, and waits while that is full: it never takes the sandbox of another."""

import json

import httpx
import pytest

from app.features import code_steps
from app.features.tools import code_executor, sandbox_tool

CODE = "def run(input):\n    return input\n"


class Service:
    """The sandbox service: busy for the first ``busy`` requests of a step sandbox, then it gives one."""

    def __init__(self, busy: int = 0) -> None:
        self.busy = busy
        self.asked: list[dict] = []  # bodies of the requests for a session

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sessions":
            self.asked.append(json.loads(request.content) if request.content else {})
            if self.busy:
                self.busy -= 1
                return httpx.Response(429, headers={"Retry-After": "2"}, json={"detail": "busy"})
            return httpx.Response(201, json={"session_id": "s1"})
        if request.url.path.endswith("/exec"):
            out = code_steps.MARKER + json.dumps({"output": "ok"})
            return httpx.Response(200, json={"stdout": out, "stderr": "", "exit_code": 0, "timed_out": False})
        return httpx.Response(200, json={})


@pytest.fixture
def waited(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The seconds that were waited for a free sandbox. Nothing waits for real."""
    seconds: list[float] = []

    async def wait(s: float) -> None:
        seconds.append(s)

    monkeypatch.setattr(sandbox_tool, "_wait", wait)
    return seconds


def serve(monkeypatch: pytest.MonkeyPatch, service: Service) -> Service:
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(service.answer)}))
    return service


async def test_a_step_asks_for_a_sandbox_of_the_steps(monkeypatch, waited) -> None:
    service = serve(monkeypatch, Service())

    assert (await code_steps.run_code(CODE, {})).ok
    assert service.asked == [{"kind": "step"}]
    assert waited == []


async def test_a_step_waits_while_all_step_sandboxes_are_busy(monkeypatch, waited) -> None:
    serve(monkeypatch, Service(busy=3))

    result = await code_steps.run_code(CODE, {})

    assert result.ok
    assert waited == [2, 2, 2]


async def test_a_step_that_waited_too_long_says_why(monkeypatch, waited) -> None:
    serve(monkeypatch, Service(busy=1000))

    result = await code_steps.run_code(CODE, {})

    assert not result.ok
    assert "busy" in result.error
    assert sum(waited) == sandbox_tool.STEP_WAIT_SECONDS


async def test_the_sandbox_of_a_conversation_is_asked_for_as_before(monkeypatch, waited) -> None:
    service = serve(monkeypatch, Service())

    executor = code_executor.CodeExecutor()
    await executor.execute_code("print(1)")

    assert service.asked == [{}]
