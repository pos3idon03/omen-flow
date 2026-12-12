"""What protects a server: no mock users, no credentials for every site, and sign-in limits per visitor."""

import httpx
import pytest

from app.config import get_settings
from app.features.auth.mock_users import load_mock_users
from app.main import create_app
from app.utils.rate_limit import limiter

SITE = "https://builder.example.com"
USERS = '[{"username": "admin", "password": "admin123", "email": "admin@local", "platform_role": "SuperAdmin"}]'


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch):
    """Build the gateway with mock accounts and these settings. Every call comes from a visitor's address."""

    def go(**settings: str):
        values = {
            "AUTH_PROVIDER": "mock", "MOCK_USERS_JSON": USERS, "CORS_ORIGINS": "",
            "JWT_SECRET": "made-up-secret-that-is-long-enough-for-hs256", **settings,
        }
        for name, value in values.items():
            monkeypatch.setenv(name, value)
        get_settings.cache_clear()
        load_mock_users()
        app = create_app()

        async def call(method: str, path: str, visitor: str = "203.0.113.5", **options) -> httpx.Response:
            transport = httpx.ASGITransport(app=app, client=(visitor, 1234))
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.request(method, path, **options)

        return call

    limiter.reset()
    yield go
    limiter.reset()
    get_settings.cache_clear()


def login(call, visitor: str = "203.0.113.5", password: str = "wrong"):
    return call("POST", "/auth/login", visitor, json={"email": "admin@local", "password": password})


# -- accounts -------------------------------------------------------------------------------------------------------------------

async def test_mock_accounts_on_a_server_let_nobody_in(start):
    """docker-compose.server.yml always sets an empty list, whatever AUTH_PROVIDER says."""
    assert (await login(start(), password="admin123")).status_code == 200
    call = start(MOCK_USERS_JSON="[]")
    assert (await login(call, password="admin123")).status_code == 401
    signup = await call("POST", "/auth/signup", json={
        "username": "eve", "email": "eve@example.com", "password": "a-long-password-1",
    })
    assert signup.status_code == 501


# -- CORS -----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("origins", ["", "*", f"{SITE}, *"])
async def test_credentials_are_never_allowed_for_every_site(start, origins):
    headers = (await start(CORS_ORIGINS=origins)("GET", "/health", headers={"Origin": "https://anyone.example"})).headers
    assert headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in headers


async def test_listed_sites_may_send_credentials(start):
    call = start(CORS_ORIGINS=f" {SITE} ")
    allowed = (await call("GET", "/health", headers={"Origin": SITE})).headers
    refused = (await call("GET", "/health", headers={"Origin": "https://anyone.example"})).headers
    assert (allowed["access-control-allow-origin"], allowed["access-control-allow-credentials"]) == (SITE, "true")
    assert "access-control-allow-origin" not in refused


# -- limits ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("address,other", [
    ("2001:db8:1:2::{:x}", "2001:db8:1:3::1"),  # one home has a /64, and picks its addresses freely
    ("::ffff:203.0.113.7", "::ffff:203.0.113.8"),  # IPv4 inside IPv6: all of them share one /64
    ("203.0.113.7", "203.0.113.8"),
])
async def test_a_visitor_has_one_limit(start, address, other):
    call = start()
    answers = [(await login(call, address.format(n))).status_code for n in range(1, 12)]
    assert answers == [401] * 10 + [429]
    assert (await login(call, other)).status_code == 401


async def test_an_address_that_is_none_still_counts(start):
    call = start()
    assert [(await login(call, "unknown")).status_code for _ in range(11)][-1] == 429
