"""The gateway as a visitor sees it, with made-up settings."""

import base64
import itertools
import time
from datetime import timedelta
from types import SimpleNamespace

import bcrypt
import httpx
import pytest

from app.config import get_settings
from app.dal import database
from app.features.auth import password_service
from app.features.auth.mock_users import load_mock_users
from app.main import create_app
from app.utils import jwt_tokens
from app.utils.rate_limit import limiter
from tests.fake_postgres import FakePostgres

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

        call.app = app
        return call

    salt = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda: salt(rounds=4))  # the real cost takes a quarter second for each hash
    limiter.reset()
    yield go
    limiter.reset()
    get_settings.cache_clear()


ANN, BOB, BOSS = (f"00000000-0000-0000-0000-00000000000{n}" for n in "abc")
PASSWORD = "a-long-password-1"
REAL = {
    "AUTH_PROVIDER": "real", "AUTH_DB_URL": "postgresql://made-up",
    "TOTP_ENCRYPTION_KEY": base64.b64encode(b"k" * 32).decode(), "FRONTEND_URL": "https://chat.example",
    "SMTP_HOST": "mail.example",
}
_HASH = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()


@pytest.fixture
def real(start, monkeypatch):
    """The gateway with real accounts: Ann (Viewer), Bob (no role) and the boss (Admin), each with ``PASSWORD``.

    ``send`` asks as a visitor, ``by`` as a person who signed in just now, with ``as_role`` as their role if it is
    given. ``token`` is that of such a person. Each call has an address of its own, so that only a
    test about limits meets one. ``mail`` holds the reset links sent, ``password_is`` says whether one counts.
    """
    pool = FakePostgres()
    gate = SimpleNamespace(pool=pool, mail=[], call=start(**REAL))
    for user_id, name, role in ((ANN, "ann", "Viewer"), (BOB, "bob", None), (BOSS, "boss", "Admin")):
        pool.add_user(user_id, f"{name}@example.com", _HASH, username=name)
        if role:
            pool.db.execute(
                "INSERT INTO auth_gateway.platform_role_assignments (user_id, role) VALUES (?, ?)", (user_id, role),
            )

    def user(email: str) -> dict | None:
        return next((row for row in pool.rows("auth.users") if row["email"] == email), None)

    def password_is(email: str, password: str) -> bool:
        return bcrypt.checkpw(password.encode(), user(email)["encrypted_password"].encode())

    async def send_mail(to: str, link: str) -> None:
        gate.mail.append((to, link))

    monkeypatch.setattr(password_service, "send_password_reset_email", send_mail)
    monkeypatch.setattr(database, "_pool", pool)
    addresses = (f"198.51.{a}.{b}" for a, b in itertools.product(range(256), range(256)))

    async def send(method: str, path: str, token: str | None = None, /, **body) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return await gate.call(method, path, next(addresses), headers=headers, json=body or None)

    def token(who: str, role: str | None = None, *, ago: timedelta = timedelta()) -> str:
        return jwt_tokens.issue_access_token(
            user_id=who, username="x", email={ANN: "ann@example.com", BOB: "bob@example.com", BOSS: "boss@example.com"}[who],
            platform_role=role, workflow_access=[], auth_time=time.time() - ago.total_seconds(),
        )

    def has_role(who: str, role: str | None) -> None:
        pool.db.execute("DELETE FROM auth_gateway.platform_role_assignments WHERE user_id = ? AND role IS NOT ?", (who, role))
        if role is not None:
            pool.db.execute(
                "INSERT OR IGNORE INTO auth_gateway.platform_role_assignments (user_id, role) VALUES (?, ?)", (who, role),
            )

    async def by(who: str, method: str, path: str, /, as_role: str | None = None, **body) -> httpx.Response:
        if as_role is not None:
            has_role(who, as_role)
        return await send(method, path, token(who, as_role), **body)

    gate.app = gate.call.app
    gate.send, gate.by, gate.token, gate.has_role, gate.user, gate.password_is = send, by, token, has_role, user, password_is
    return gate
