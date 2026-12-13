"""Which sites may call the API from a browser."""

import httpx
import pytest
from fastapi import FastAPI

from app.main import add_cors

SITE = "https://builder.example.com"


async def _answer(origin: str) -> httpx.Headers:
    app = FastAPI()
    add_cors(app)
    app.get("/x")(lambda: "ok")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return (await client.get("/x", headers={"Origin": origin})).headers


@pytest.mark.parametrize("value", [None, "", " , "])
async def test_without_a_list_no_other_site(monkeypatch, value):
    """The secret and the passwords of an installation at home are public, and any website can be open beside it."""
    if value is None:
        monkeypatch.delenv("CORS_ORIGINS", raising=False)
    else:
        monkeypatch.setenv("CORS_ORIGINS", value)

    assert "access-control-allow-origin" not in await _answer("https://anyone.example")


@pytest.mark.parametrize("value", ["*", f"{SITE}, *"])
async def test_every_site_but_without_credentials(monkeypatch, value):
    monkeypatch.setenv("CORS_ORIGINS", value)

    headers = await _answer("https://anyone.example")

    assert headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in headers


async def test_only_the_listed_sites(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", f"{SITE}, https://chat.example.com")

    allowed = await _answer(SITE)
    refused = await _answer("https://anyone.example")

    assert allowed["access-control-allow-origin"] == SITE
    assert allowed["access-control-allow-credentials"] == "true"
    assert "access-control-allow-origin" not in refused
