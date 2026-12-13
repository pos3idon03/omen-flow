"""When the server behind the proxy does not start, the proxy ends with an error, so that Docker starts both again."""

import asyncio
import signal
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import api_server  # noqa: E402


class Backend:
    pid, returncode = 1, None

    def send_signal(self, number):
        self.stopped_with, self.returncode = number, 0

    async def wait(self):
        return 0


@pytest.fixture
def backend(monkeypatch):
    made = Backend()

    async def create(*args, **kwargs):
        return made

    async def at_once(seconds):
        return None

    monkeypatch.setattr(api_server.asyncio, "create_subprocess_exec", create)
    monkeypatch.setattr(api_server.asyncio, "sleep", at_once)
    return made


def start() -> None:
    async def lifespan():
        async with api_server.lifespan(api_server.app):
            pass

    asyncio.run(lifespan())


def test_a_server_that_never_answers_ends_the_proxy(backend, monkeypatch):
    tries = []

    async def refused(host, port):
        tries.append(port)
        raise ConnectionRefusedError

    monkeypatch.setattr(api_server.asyncio, "open_connection", refused)
    with pytest.raises(RuntimeError):
        start()
    assert len(tries) == 60 and backend.stopped_with == signal.SIGTERM


def test_a_server_that_answers_is_used(backend, monkeypatch):
    class Writer:
        def close(self):
            return None

    async def accepted(host, port):
        return None, Writer()

    monkeypatch.setattr(api_server.asyncio, "open_connection", accepted)
    start()
