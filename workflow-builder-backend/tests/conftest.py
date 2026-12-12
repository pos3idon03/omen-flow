"""Shared test fixtures: in-memory Supabase, in-memory Redis/arq, ASGI client.

Environment is set before ``app`` is imported so modules that read it at
import time (e.g. WEBHOOK_BASE_URL) see the test values.
"""

import os

from cryptography.fernet import Fernet

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["WEBHOOK_BASE_URL"] = "https://omen.example"
os.environ["ENFORCE_AUTH"] = "false"

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.utils.encryption import encrypt_value  # noqa: E402
from app.dal.database import db_manager  # noqa: E402
from app.features.queue.redis_pool import redis_manager  # noqa: E402
from app.main import app  # noqa: E402
from tests.fakes import FakeDB, FakeRedisHandle  # noqa: E402


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> FakeDB:
    fake = FakeDB()
    monkeypatch.setattr(db_manager, "table", fake.table)
    return fake


@pytest.fixture
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedisHandle:
    handle = FakeRedisHandle()
    monkeypatch.setattr(redis_manager, "_redis", handle.redis)
    monkeypatch.setattr(redis_manager, "_arq_pool", handle.arq_pool)
    return handle


@pytest.fixture
async def client():
    """ASGI client over the app. Lifespan is not run (no DB, Redis or loops)."""
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def telegram_channel(fake_db: FakeDB) -> dict:
    """An active shared Telegram channel (token ``123:abc``, stored encrypted) whose webhook secret is ``secret1``."""
    row = {
        "id": "chan-tg-1",
        "channel_type": "telegram",
        "name": "Telegram",
        "config": {"bot_token": encrypt_value("123:abc")},
        "is_active": True,
        "event_key": "secret1",
        "user_id": None,
    }
    fake_db.seed("trigger_channels", row)
    return row


class FakeSlackAPI:
    """Answers Slack Web API calls made through ``slack_client`` and records them.

    ``auth_test(...)`` makes every token valid with that identity;
    ``reject(code)`` makes ``auth.test`` fail. ``bad_tokens`` are refused with
    ``invalid_auth`` whatever the identity.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.identity: dict | None = None
        self.error: str | None = None
        self.bad_tokens: set[str] = set()
        self.tokens_checked: list[str] = []
        self.bot_id: str | None = "B1"
        self.on_auth_test = None  # called, without arguments, on each auth.test

    def auth_test(self, *, user_id: str, user: str, team_id: str, team: str) -> None:
        self.identity = {"user_id": user_id, "user": user, "team_id": team_id, "team": team}
        self.error = None

    def reject(self, code: str) -> None:
        self.error = code

    @property
    def posts(self) -> list[dict]:
        import json

        return [
            json.loads(r.content) for r in self.requests if r.url.path.endswith("chat.postMessage")
        ]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if request.url.path.endswith("auth.test"):
            self.tokens_checked.append(token)
            if self.on_auth_test:
                self.on_auth_test()
            if self.error or token in self.bad_tokens:
                return httpx.Response(200, json={"ok": False, "error": self.error or "invalid_auth"})
            return httpx.Response(
                200, json={"ok": True, "bot_id": self.bot_id, **(self.identity or {})},
            )
        return httpx.Response(200, json={"ok": True})


@pytest.fixture
def slack_api(monkeypatch: pytest.MonkeyPatch) -> FakeSlackAPI:
    from app.features.channels import slack_client

    api = FakeSlackAPI()
    transport = httpx.MockTransport(api.handle)
    monkeypatch.setattr(
        slack_client, "_client",
        lambda: httpx.AsyncClient(transport=transport, follow_redirects=False),
    )
    return api
