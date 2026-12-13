"""The gateway as a visitor sees it, with made-up settings."""

import httpx
import pytest

from app.config import get_settings
from app.features.auth.mock_users import load_mock_users
from app.main import create_app
from app.utils.rate_limit import limiter

USERS = '[{"username": "admin", "password": "admin123", "email": "admin@local", "platform_role": "SuperAdmin"}]'


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch):
    """Build the gateway with mock accounts and these settings. Every call comes from a visitor's address."""

    def go(**settings: str):
        values = {
            "AUTH_PROVIDER": "mock", "MOCK_USERS_JSON": USERS, "CORS_ORIGINS": "", "AUTH_SERVICE_KEY": "",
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
