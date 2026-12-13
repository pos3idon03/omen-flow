"""The gateway as a visitor sees it, with made-up settings."""

import base64
import itertools
import json
import time
from datetime import timedelta
from types import SimpleNamespace

import bcrypt
import httpx
import pytest
from supabase_auth.errors import AuthRetryableError

from app.config import get_settings
from app.dal import database
from app.features.auth import password_service, supabase_auth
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

    limiter.reset()
    yield go
    limiter.reset()
    get_settings.cache_clear()


ANN, BOB, BOSS = (f"00000000-0000-0000-0000-00000000000{n}" for n in "abc")
PASSWORD = "a-long-password-1"
REAL = {
    "AUTH_PROVIDER": "real", "SUPABASE_URL": "https://x.example", "SUPABASE_KEY": "made-up-anon",
    "SUPABASE_SERVICE_ROLE_KEY": "made-up-service-role", "SUPABASE_DB_URL": "postgresql://made-up",
    "TOTP_ENCRYPTION_KEY": base64.b64encode(b"k" * 32).decode(), "FRONTEND_URL": "https://chat.example",
}


@pytest.fixture
def real(start, monkeypatch):
    """The gateway with real accounts: Ann (Viewer), Bob (no role) and the boss (Admin).

    ``send`` asks as a visitor, ``by`` as a person who signed in just now, with ``as_role`` as their role if it is
    given. ``token`` is that of such a person. Each call has an address of its own, so that only a
    test about limits meets one. ``passwords`` are those that Supabase knows, ``mail`` the reset links sent.
    """
    pool = FakePostgres()
    gate = SimpleNamespace(
        pool=pool, mail=[], passwords={}, supabase_down=False,
        call=start(**REAL),
    )
    for user_id, name, role in ((ANN, "ann", "Viewer"), (BOB, "bob", None), (BOSS, "boss", "Admin")):
        pool.add_user(user_id, f"{name}@example.com", username=name)
        gate.passwords[f"{name}@example.com"] = (user_id, PASSWORD)
        if role:
            pool.db.execute(
                "INSERT INTO auth_gateway.platform_role_assignments (user_id, role) VALUES (?, ?)", (user_id, role),
            )

    def sign_in(request: httpx.Request) -> httpx.Response:
        if gate.supabase_down:
            return httpx.Response(502, text="Bad gateway of postgresql://secret")
        sent = json.loads(request.content)
        user_id, password = gate.passwords.get(sent["email"], (None, None))
        if password is None or sent["password"] != password:
            return httpx.Response(400, json={"error_description": "Invalid login credentials"})
        return httpx.Response(200, json={"user": {"id": user_id, "email": sent["email"], "user_metadata": {}}})

    def update_user(user_id: str, change: dict):
        if gate.supabase_down:
            raise AuthRetryableError("down at postgresql://secret", 502)
        if "password" in change:
            email = next(email for email, (known, _) in gate.passwords.items() if known == user_id)
            gate.passwords[email] = (user_id, change["password"])
        return SimpleNamespace(user=SimpleNamespace(user_metadata=change.get("user_metadata", {})))

    def delete_user(user_id: str):
        pool.db.execute("DELETE FROM auth.users WHERE id = ?", (user_id,))

    async def send_mail(to: str, link: str) -> None:
        gate.mail.append((to, link))

    class Client(httpx.AsyncClient):
        def __init__(self, **options):
            super().__init__(**options, transport=httpx.MockTransport(sign_in))

    salt = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda: salt(rounds=4))  # the real cost takes seconds for each person
    monkeypatch.setattr(supabase_auth, "httpx", SimpleNamespace(AsyncClient=Client))
    monkeypatch.setattr(password_service, "send_password_reset_email", send_mail)
    monkeypatch.setattr(database, "_pool", pool)
    monkeypatch.setattr(database, "_supabase", SimpleNamespace(auth=SimpleNamespace(admin=SimpleNamespace(
        update_user_by_id=update_user, delete_user=delete_user, generate_link=lambda link: None,
    ))))
    addresses = (f"198.51.{a}.{b}" for a, b in itertools.product(range(256), range(256)))

    async def send(method: str, path: str, token: str | None = None, /, **body) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return await gate.call(method, path, next(addresses), headers=headers, json=body or None)

    def token(who: str, role: str | None = None, *, ago: timedelta = timedelta()) -> str:
        return jwt_tokens.issue_access_token(
            user_id=who, username="x", email=next(e for e, (known, _) in gate.passwords.items() if known == who),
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
    gate.send, gate.by, gate.token, gate.has_role = send, by, token, has_role
    return gate
