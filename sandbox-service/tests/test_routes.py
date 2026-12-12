"""The HTTP side of the service."""

import httpx
import pytest

import main
from app.routes import sessions

SID = "s1"


@pytest.fixture
async def client(manager, monkeypatch):
    monkeypatch.setattr(sessions, "container_manager", manager)
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_path_outside_the_workspace_is_a_bad_request(client):
    files = f"/sessions/{SID}/files"
    outside = "../etc/passwd"

    answers = [
        await client.get(f"{files}/read", params={"path": outside}),
        await client.get(f"{files}/read-binary", params={"path": outside}),
        await client.post(f"{files}/write", json={"path": outside, "content": "x"}),
        await client.post(f"{files}/write-binary", data={"path": outside}, files={"file": b"x"}),
    ]

    assert [a.status_code for a in answers] == [400, 400, 400, 400]
