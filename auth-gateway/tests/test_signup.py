"""Sign-up can be closed, so that only an administrator adds people."""

from types import SimpleNamespace

import httpx
import pytest

from app.config import get_settings
from app.dal import database
from app.main import create_app

BODY = {"username": "eve", "email": "eve@example.com", "password": "a-long-password-1"}


@pytest.fixture
def created_users(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Real accounts, with a fake Supabase that records the users it is asked for."""
    users: list[dict] = []

    def create_user(user: dict):
        users.append(user)
        return SimpleNamespace(user=SimpleNamespace(
            id="11111111-1111-1111-1111-111111111111",
            email=user["email"],
            user_metadata=user["user_metadata"],
        ))

    supabase = SimpleNamespace(auth=SimpleNamespace(admin=SimpleNamespace(create_user=create_user)))

    class FakePool:
        def acquire(self):
            return self

        async def __aenter__(self):
            return None

        async def __aexit__(self, *_exc):
            return None

    monkeypatch.setattr(database, "_supabase", supabase)
    monkeypatch.setattr(database, "_pool", FakePool())
    for name, value in {
        "AUTH_PROVIDER": "real",
        "JWT_SECRET": "made-up-secret-that-is-long-enough-for-hs256",
        "SUPABASE_URL": "https://x.example",
        "SUPABASE_KEY": "made-up",
        "SUPABASE_SERVICE_ROLE_KEY": "made-up",
        "SUPABASE_DB_URL": "postgresql://made-up",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("SIGNUP_ENABLED", raising=False)
    get_settings.cache_clear()
    yield users
    get_settings.cache_clear()


async def _sign_up() -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post("/auth/signup", json=BODY)


async def test_closed_sign_up_creates_no_account(created_users, monkeypatch):
    monkeypatch.setenv("SIGNUP_ENABLED", "false")

    answer = await _sign_up()

    assert answer.status_code == 403
    assert "administrator" in answer.json()["detail"]
    assert created_users == []


async def test_sign_up_is_open_unless_it_is_closed(created_users):
    answer = await _sign_up()

    assert answer.status_code == 200
    assert [u["email"] for u in created_users] == [BODY["email"]]
