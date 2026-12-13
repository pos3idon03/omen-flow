"""The HTTP side of the service: the key, and the answers to bad paths."""

import os

import httpx
import pytest

import main
from app import auth
from app.routes import sessions
from app.services import container_manager
from app.services.container_manager import ContainerManager

SID = "s1"
KEY = "made-up-test-key"
HEADERS = {"x-sandbox-api-key": KEY}


@pytest.fixture
async def client(manager, monkeypatch):
    """Sends no key by itself. The service is configured with ``KEY``."""
    monkeypatch.setattr(sessions, "container_manager", manager)
    monkeypatch.setattr(main, "container_manager", manager)
    monkeypatch.setattr(auth, "SANDBOX_API_KEY", KEY)
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _every_route() -> list[tuple[str, str]]:
    """Method and path of every call the service answers, except /health."""
    calls = [
        (method.upper(), path.replace("{session_id}", SID))
        for path, methods in main.app.openapi()["paths"].items()
        for method in methods
        if path != "/health"
    ]
    return calls + [("GET", "/docs"), ("GET", "/redoc"), ("GET", "/openapi.json"), ("GET", "/no-such-page")]


def test_the_route_list_is_not_empty():
    assert ("POST", "/sessions") in _every_route()


@pytest.mark.parametrize(("method", "path"), _every_route())
@pytest.mark.parametrize("headers", [{}, {"x-sandbox-api-key": ""}, {"x-sandbox-api-key": "wrong"}, {"x-sandbox-api-key": "é".encode()}])
async def test_missing_or_wrong_key_is_refused(client, fake_docker, method, path, headers):
    answer = await client.request(method, path, headers=headers)

    assert answer.status_code == 403
    assert KEY not in answer.text
    assert fake_docker.started == []


@pytest.mark.parametrize(("method", "path"), _every_route())
@pytest.mark.parametrize("headers", [{}, {"x-sandbox-api-key": ""}, HEADERS])
async def test_without_a_configured_key_everything_is_refused(client, monkeypatch, fake_docker, method, path, headers):
    monkeypatch.setattr(auth, "SANDBOX_API_KEY", "")

    answer = await client.request(method, path, headers=headers)

    assert answer.status_code == 503
    assert "SANDBOX_API_KEY" in answer.json()["detail"]
    assert fake_docker.started == []


@pytest.mark.parametrize("key", [KEY, ""])
async def test_health_needs_no_key(client, monkeypatch, key):
    monkeypatch.setattr(auth, "SANDBOX_API_KEY", key)

    assert (await client.get("/health")).status_code == 200


async def test_host_header_cannot_pretend_to_be_health(client):
    """``request.url`` is built from the Host header, so it must not decide."""
    answer = await client.post("/sessions", headers={"host": "x/health?"})

    assert answer.status_code == 403


async def test_right_key_starts_a_container_that_never_sees_it(client, fake_docker):
    answer = await client.post("/sessions", headers=HEADERS)

    assert answer.status_code == 201
    [started] = fake_docker.started
    assert KEY not in repr(started)
    assert "environment" not in started


@pytest.mark.parametrize("key", [KEY, ""])
async def test_start_says_when_the_key_is_missing(client, monkeypatch, caplog, key):
    monkeypatch.setattr(auth, "SANDBOX_API_KEY", key)

    async with main.lifespan(main.app):
        pass

    assert ("SANDBOX_API_KEY is not set" in caplog.text) is (key == "")
    assert KEY not in caplog.text


async def test_path_outside_the_workspace_is_a_bad_request(client):
    files = f"/sessions/{SID}/files"
    outside = "../etc/passwd"
    client.headers.update(HEADERS)

    answers = [
        await client.get(f"{files}/read", params={"path": outside}),
        await client.get(f"{files}/read-binary", params={"path": outside}),
        await client.post(f"{files}/write", json={"path": outside, "content": "x"}),
        await client.post(f"{files}/write-binary", data={"path": outside}, files={"file": b"x"}),
    ]

    assert [a.status_code for a in answers] == [400, 400, 400, 400]


@pytest.mark.parametrize("command", ["echo \0", "x" * (ContainerManager._MAX_COMMAND_LENGTH + 1)])
async def test_a_command_that_cannot_be_is_a_bad_request(client, command):
    answer = await client.post(f"/sessions/{SID}/exec", json={"command": command}, headers=HEADERS)
    assert answer.status_code == 400 and answer.json()["detail"].startswith("Command")


async def test_the_longest_command_is_accepted(client):
    command = "true #".ljust(ContainerManager._MAX_COMMAND_LENGTH, "x")
    assert (await client.post(f"/sessions/{SID}/exec", json={"command": command}, headers=HEADERS)).status_code == 200


async def test_a_file_that_is_too_large(client, workspace, monkeypatch):
    monkeypatch.setattr(container_manager, "MAX_FILE_BYTES", 1024 ** 2)
    (workspace / "a.bin").write_bytes(b"x" * (1024 ** 2 + 1))
    answer = await client.get(f"/sessions/{SID}/files/read-binary", params={"path": "a.bin"}, headers=HEADERS)
    assert answer.status_code == 413 and "more than 1 MB" in answer.json()["detail"]


async def test_a_file_that_took_too_long_to_write(client, workspace, monkeypatch):
    """The backend tells it from other failures by the 504."""
    monkeypatch.setattr(container_manager, "FILE_SECONDS", 0.3)
    os.mkfifo(workspace / "pipe")
    answer = await client.post(f"/sessions/{SID}/files/write", json={"path": "pipe", "content": "x"}, headers=HEADERS)
    assert answer.status_code == 504 and "timed out" in answer.json()["detail"]


async def test_the_answer_says_that_the_output_was_cut(client):
    for command, cut in (("echo short", False), ("yes | head -c 200000", True)):
        answer = await client.post(f"/sessions/{SID}/exec", json={"command": command}, headers=HEADERS)
        assert answer.json()["truncated"] is cut


async def test_the_start_removes_what_was_left_before_it_takes_calls(client, manager, fake_docker, monkeypatch):
    monkeypatch.setattr(container_manager, "SANDBOX_INSTALLATION", "omen")
    fake_docker.labels = {"old": {"sandbox.session": "a", "sandbox.installation": "omen"}}
    async with main.lifespan(main.app):
        assert fake_docker.labels == {}


async def test_it_also_starts_while_docker_does_not_answer(client, manager, monkeypatch, caplog):
    async def down():
        raise ConnectionError

    monkeypatch.setattr(manager, "remove_leftovers", down)
    async with main.lifespan(main.app):
        assert (await client.get("/health")).status_code == 200
    assert "ConnectionError" in caplog.text
