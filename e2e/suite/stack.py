"""The running app, as run.sh started it: where it answers and how to reach its containers."""

import json
import os
import shlex
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

E2E = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get("E2E_SRC") or E2E.parent)  # what the app was built from
PROJECT = os.environ.get("E2E_PROJECT", "omen-e2e")
BUILDER = f"http://127.0.0.1:{os.environ.get('E2E_BUILDER_PORT', '24000')}"
CHAT = f"http://127.0.0.1:{os.environ.get('E2E_CHAT_PORT', '24001')}"
FAKES = f"http://127.0.0.1:{os.environ.get('E2E_FAKES_PORT', '24002')}"

LIMIT = 30.0  # seconds that a person would still wait

T = TypeVar("T")


def _read_settings() -> dict[str, str]:
    lines = (E2E / "e2e.env").read_text().splitlines()
    pairs = (line.split("=", 1) for line in lines if line and not line.startswith("#"))
    return {name: value.strip("'") for name, value in pairs}


SETTINGS = _read_settings()


def wait_until(check: Callable[[], T], what: str, limit: float = LIMIT) -> T:
    """The first answer of ``check`` that is true. Fails with ``what`` should have happened."""
    end = time.monotonic() + limit
    while True:
        found = check()
        if found:
            return found
        if time.monotonic() > end:
            raise AssertionError(f"After {limit:.0f} s still not true: {what}")
        time.sleep(0.2)


def compose(*args: str, env: dict[str, str] | None = None, stdin: str | None = None, check: bool = True) -> str:
    """``docker compose`` for the stack of the tests. Returns what it printed."""
    done = subprocess.run(
        [E2E / "compose.sh", *args], env={**os.environ, **(env or {})}, input=stdin, text=True, capture_output=True,
    )
    if check and done.returncode:
        raise AssertionError(f"docker compose {shlex.join(args)} failed:\n{done.stdout}{done.stderr}")
    return done.stdout + ("" if check else done.stderr)


def inside(service: str, *command: str, stdin: str | None = None, check: bool = True) -> str:
    """Run a command in a container of the app."""
    return compose("exec", "-T", service, *command, stdin=stdin, check=check)


def python_in(service: str, code: str) -> str:
    return inside(service, "python", "-", stdin=code)


def sql(statement: str) -> str:
    """Ask the database of the app. Rows as lines, columns separated by ``|``."""
    return inside("app-db", "psql", "-U", "omen", "-tA", "-v", "ON_ERROR_STOP=1", "-c", statement).strip()


_PARTS = {  # what only answers inside the networks of the app
    "mcp-word": 8025, "mcp-excel": 8023, "mcp-powerpoint": 8026, "mcp-pdf": 8027, "mcp-markitdown": 8024,
    "mcp-drawio": 8018, "mcp-yahoo-finance": 8019, "gotenberg": 3000, "searxng": 8080, "documents-reader": 8030,
    "sandbox-service": 8005,
    "auth-gateway": 8100, "redis": 6379, "supabase-gateway": 8000, "workflow-builder-backend": 8000,
}


def closed_ports() -> dict[str, int]:
    """Which parts of the app do not answer yet, seen from the worker."""
    code = f"""
import json, socket
closed = {{}}
for host, port in {_PARTS!r}.items():
    try:
        socket.create_connection((host, port), 2).close()
    except OSError:
        closed[host] = port
print(json.dumps(closed))
"""
    return json.loads(python_in("workflow-worker", code))
