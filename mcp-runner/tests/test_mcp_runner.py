"""Runs the real service in its own process, with a fake uvx and npx on PATH."""

import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anyio
import httpx
import pytest
from mcp import ClientSession, McpError, types
from mcp.client.streamable_http import streamable_http_client

HERE = Path(__file__).parent
KEY = "service-key-123"
HEADERS = {"x-mcp-runner-key": KEY}


class Service:
    def __init__(self, tmp_path: Path, **settings):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for name in ("uvx", "npx"):
            script = bin_dir / name
            script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{HERE / "fake_uvx.py"}" "$@"\n')
            script.chmod(0o755)
        self.starts = tmp_path / "starts"
        self.log = tmp_path / "log"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "PARENT_ONLY": "parent-value",
            "MCP_RUNNER_API_KEY": KEY,
            **{f"MCP_RUNNER_{k.upper()}": str(v) for k, v in settings.items()},
        }
        with open(self.log, "w") as log:
            self.process = subprocess.Popen(
                [sys.executable, "-c", f"import api_server; api_server.main({port})"],
                cwd=HERE.parent, env=env, stdout=log, stderr=log,
            )
        wait_for(self._healthy)

    def _healthy(self):
        try:
            return httpx.get(f"{self.url}/health").status_code == 200
        except httpx.TransportError:
            return False

    def put(self, *args, command="uvx", headers=HEADERS, **env):
        body = {"command": command, "args": list(args), "env": {"STARTS": str(self.starts), **env}}
        return httpx.put(f"{self.url}/servers", json=body, headers=headers, timeout=30)

    def start(self, *args, **env) -> str:
        response = self.put(*args, **env)
        assert response.status_code == 200, response.text
        return response.json()["id"]

    def with_session(self, server_id, use):
        async def run():
            url = f"{self.url}/servers/{server_id}/mcp"
            async with (
                httpx.AsyncClient(headers=HEADERS, timeout=30) as client,
                streamable_http_client(url, http_client=client) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                try:
                    return await use(session)
                except McpError as exc:  # raised outside, or the task groups wrap it
                    return exc

        result = anyio.run(run)
        if isinstance(result, McpError):
            raise result
        return result

    def call(self, server_id, tool, **args) -> types.CallToolResult:
        """Not call_tool(): the client of the SDK checks the output schema, tiny_server breaks it."""
        request = types.ClientRequest(types.CallToolRequest(params=types.CallToolRequestParams(name=tool, arguments=args)))
        return self.with_session(server_id, lambda s: s.send_request(request, types.CallToolResult))

    def starts_of(self, mode):
        return self.starts.read_text().split().count(mode)


def wait_for(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)


def gone(pids):
    def alive(pid):
        try:
            return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
        except (FileNotFoundError, ProcessLookupError):
            return False

    return not any(alive(pid) for pid in pids.values())


@pytest.fixture
def service(tmp_path, request):
    running = Service(tmp_path, **getattr(request, "param", {}))
    yield running
    running.process.terminate()
    running.process.wait(15)


def settings(**values):
    return pytest.mark.parametrize("service", [values], indirect=True)


def test_tools_and_results_pass_unchanged(service):
    server_id = service.start("a")

    async def list_all(session):
        first = await session.list_tools()
        return first, await session.list_tools(params=types.PaginatedRequestParams(cursor=first.nextCursor))

    first, second = service.with_session(server_id, list_all)
    assert first.tools[0].outputSchema["required"] == ["n"]
    assert first.tools[0].annotations.readOnlyHint is True
    assert [t.name for t in second.tools] == ["pids"]
    # The arguments break the input schema and the result breaks the output schema.
    result = service.call(server_id, "echo", n="text", empty=None)
    assert result.isError is True
    assert result.structuredContent == {"got": {"n": "text", "empty": None}, "nothing": None}
    assert result.content[0].text == "hi"


def test_same_config_shares_one_process(service):
    with ThreadPoolExecutor(5) as pool:
        ids = set(pool.map(lambda _: service.start("a", TOKEN="s3cret"), range(5)))
    assert ids == {service.start("a", TOKEN="s3cret")}
    assert service.starts_of("a") == 1
    assert service.start("a", TOKEN="other") not in ids


def test_different_servers_start_at_the_same_time_and_fail_apart(service):
    with ThreadPoolExecutor(8) as pool:
        ids = list(pool.map(lambda n: service.start("a", N=str(n)), range(8)))
    pids = [service.call(i, "pids").structuredContent for i in ids]
    assert len({p["root"] for p in pids}) == 8
    os.kill(pids[0]["root"], 9)
    wait_for(lambda: gone(pids[0]))
    assert [service.call(i, "pids").structuredContent for i in ids[1:]] == pids[1:]


def test_key_is_required(service):
    assert service.put("a", headers={}).status_code == 403
    assert service.put("a", headers={"x-mcp-runner-key": "wrong"}).status_code == 403
    assert httpx.post(f"{service.url}/servers/x/mcp").status_code == 403
    assert httpx.get(f"{service.url}/openapi.json").status_code == 403
    assert httpx.get(f"{service.url}/health").json() == {"status": "ok", "service": "mcp-runner"}


def test_empty_key_refuses_to_start():
    env = {**os.environ, "MCP_RUNNER_API_KEY": ""}
    result = subprocess.run([sys.executable, "api_server.py"], cwd=HERE.parent, env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert "MCP_RUNNER_API_KEY is empty" in result.stderr


def test_unknown_id(service):
    assert httpx.post(f"{service.url}/servers/nope/mcp", headers=HEADERS, json={}).status_code == 404


def test_bad_config_is_refused_without_its_secrets(service):
    for response in (
        service.put("a", command="bash", TOKEN="s3cret"),
        service.put(TOKEN="s3cret"),
        service.put("a", TOKEN="s3cret\0"),
        service.put("a", TOKEN=["s3cret"]),
        httpx.put(f"{service.url}/servers", headers=HEADERS, content='{"env": {"TOKEN": "s3cret"'),
    ):
        assert response.status_code == 422
        assert "s3cret" not in response.text


def test_failed_start_tells_why_without_secrets(service):
    secret = 'pa"ss\nsecond-line'
    response = service.put("fail", SECRET=secret, FLAG="1")
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "bad key ***" in detail
    assert "flag=*** 21 items" in detail
    assert len(detail) <= 2000
    for part in ("pa\"ss", "second-line"):
        assert part not in detail
        assert part not in service.log.read_text()


@settings(start_timeout=1)
def test_silent_server_times_out(service):
    response = service.put("hang")
    assert response.status_code == 504
    assert "did not answer within 1 seconds" in response.json()["detail"]


def test_server_does_not_see_the_service_environment(service):
    server_id = service.start("a", TOKEN="mine")
    env = service.call(server_id, "env").structuredContent
    assert env["TOKEN"] == "mine"
    assert KEY not in env.values()
    assert "PARENT_ONLY" not in env
    assert service.call(server_id, "runner_environ").structuredContent == {"denied": True}


def test_crash_during_a_call_fails_fast_and_the_next_call_works(service):
    server_id = service.start("a")
    before = service.call(server_id, "pids").structuredContent
    began = time.monotonic()
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(service.call, server_id, "sleep", seconds=60)
        time.sleep(1)
        with pytest.raises(McpError):
            service.call(server_id, "crash")
        with pytest.raises(McpError):
            waiting.result(10)
    assert time.monotonic() - began < 10
    after = service.call(server_id, "pids").structuredContent
    assert after["server"] != before["server"]
    assert gone(before)


@settings(idle_seconds=1)
def test_idle_server_stops_but_not_during_a_call(service):
    server_id = service.start("a")
    pids = service.call(server_id, "pids").structuredContent
    assert service.call(server_id, "sleep", seconds=3).content[0].text == "hi"
    assert service.starts_of("a") == 1
    wait_for(lambda: gone(pids))
    assert service.call(server_id, "pids").structuredContent["server"] != pids["server"]


@settings(max_servers=2)
def test_limit_stops_the_longest_idle_and_refuses_when_all_are_busy(service):
    first, second = service.start("a"), service.start("b")
    service.call(first, "pids")
    second_pids = service.call(second, "pids").structuredContent
    first_pids = service.call(first, "pids").structuredContent
    third = service.start("c")
    assert gone(second_pids) and not gone(first_pids)
    with ThreadPoolExecutor(2) as pool:
        calls = [pool.submit(service.call, i, "sleep", seconds=3) for i in (first, third)]
        time.sleep(1.5)
        assert service.put("d").status_code == 503
        assert httpx.post(f"{service.url}/servers/{second}/mcp", headers=HEADERS, json={}).status_code == 503
        assert [c.result().content[0].text for c in calls] == ["hi", "hi"]


def test_shutdown_leaves_no_process(service):
    pids = [service.call(service.start(mode), "pids").structuredContent for mode in ("a", "stubborn")]
    service.process.terminate()
    service.process.wait(10)
    assert all(gone(p) for p in pids)
