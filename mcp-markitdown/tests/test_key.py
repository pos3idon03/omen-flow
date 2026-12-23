"""The MCP servers answer only the app, which sends a key. Each has a copy of the same check."""

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "shared"))

import mcp_auth_middleware as check  # noqa: E402

KEY = "made-up-key"
SERVERS = ("excel-mcp", "mcp-markitdown", "mcp-yahoo-finance", "pdf-mcp", "powerpoint-mcp", "word-mcp")


@pytest.fixture
def reached(monkeypatch):
    """Which requests came through, and a client."""
    monkeypatch.setattr(check, "MCP_API_KEY", KEY)
    app, came = FastAPI(), []
    app.add_middleware(check.MCPInternalAuthMiddleware)

    @app.api_route("/{path:path}", methods=["GET", "POST", "DELETE"])
    async def any_path(path: str):
        came.append(path)
        return {}

    return came, TestClient(app)


@pytest.mark.parametrize("server", SERVERS)
def test_every_server_has_the_same_check_and_uses_it(server):
    shared = (ROOT / "shared" / "mcp_auth_middleware.py").read_text()
    assert (ROOT / server / "mcp_auth_middleware.py").read_text() == shared
    used = [path for path in (ROOT / server).glob("*.py") if "add_middleware(MCPInternalAuthMiddleware" in path.read_text()]
    assert used, "the check is there and nobody asks it"


@pytest.mark.parametrize("key", [None, "", " ", "wrong", KEY + "x", KEY[:-1], KEY.upper()])
@pytest.mark.parametrize("method,path", [("POST", "/mcp"), ("GET", "/mcp"), ("DELETE", "/"), ("GET", "/health/x"), ("GET", "//health")])
def test_without_the_key_nothing_comes_through(reached, method, path, key):
    came, client = reached
    response = client.request(method, path, headers={} if key is None else {"x-mcp-api-key": key})
    assert response.status_code == 403 and came == [] and KEY not in response.text


def test_the_key_opens_it(reached):
    came, client = reached
    assert client.post("/mcp", headers={"x-mcp-api-key": KEY}).status_code == 200 and came == ["mcp"]


def test_only_the_health_check_needs_none(reached):
    came, client = reached
    assert client.get("/health").status_code == 200 and came == ["health"]


@pytest.mark.parametrize("host", ["x/health?", "x/health#", "x/health", "[::1]/health?"])
def test_the_host_header_cannot_pretend_to_be_the_health_check(reached, host):
    """The check reads ``request.url``, which older versions of Starlette built from this header unchecked."""
    came, client = reached
    assert client.post("/mcp", headers={"Host": host}).status_code == 403 and came == []
