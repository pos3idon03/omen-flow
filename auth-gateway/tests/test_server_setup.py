"""What protects a server: no mock users, no credentials for every site, and sign-in limits per visitor."""

import pytest

SITE = "https://builder.example.com"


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

@pytest.mark.parametrize("origins", ["*", f"{SITE}, *"])
async def test_credentials_are_never_allowed_for_every_site(start, origins):
    headers = (await start(CORS_ORIGINS=origins)("GET", "/health", headers={"Origin": "https://anyone.example"})).headers
    assert headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in headers


@pytest.mark.parametrize("origins", ["", " , "])
async def test_without_a_list_no_other_site_may_call(start, origins):
    """The secret and the passwords of an installation at home are public, and any website can be open beside it."""
    call = start(CORS_ORIGINS=origins)
    other = {"Origin": "https://anyone.example"}
    ask = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    asked = await call("OPTIONS", "/auth/login", headers=other | ask)
    assert asked.status_code == 400 and "access-control-allow-origin" not in asked.headers
    assert "access-control-allow-origin" not in (await call("GET", "/health", headers=other)).headers
    of_the_app = await call("POST", "/auth/login", headers=other, json={"email": "admin@local", "password": "admin123"})
    assert of_the_app.status_code == 200, "the apps send an Origin too, through their own address"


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


@pytest.mark.parametrize("value,kept", [
    (None, "memory://"), ("", "memory://"), ("  ", "memory://"),
    ("redis://:pw@redis:6379/1", "redis://:pw@redis:6379/1"),  # several gateways count together there
])
def test_the_counts_are_kept_where_the_setting_says(monkeypatch, value, kept):
    from app.utils import rate_limit

    if value is None:
        monkeypatch.delenv("RATE_LIMIT_STORAGE_URL", raising=False)
    else:
        monkeypatch.setenv("RATE_LIMIT_STORAGE_URL", value)
    assert rate_limit.storage() == kept


async def test_an_address_that_is_none_still_counts(start):
    call = start()
    assert [(await login(call, "unknown")).status_code for _ in range(11)][-1] == 429
