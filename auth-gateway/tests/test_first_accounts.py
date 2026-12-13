"""A new server has no account with a password that anybody could know, and it does not start half configured."""

import uuid
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from supabase_auth.errors import AuthApiError

from app.config import Settings
from app.dal import database
from app.features.bootstrap.seed_admin import seed_initial_admin_if_needed
from app.features.seeder import run_dev_seed
from tests.conftest import REAL
from tests.fake_postgres import FakePostgres

SECRET = "made-up-secret-that-is-long-enough-for-hs256"


@pytest.fixture
def server(start, monkeypatch):
    """A real gateway over an empty database. Returns the accounts it was asked to create."""
    pool, created = FakePostgres(), []

    def create_user(user: dict):
        if pool.rows("auth.users"):
            raise AuthApiError("User already registered", 422, None)
        created.append(user)
        user_id = str(uuid.uuid4())
        pool.add_user(user_id, user["email"])
        return SimpleNamespace(user=SimpleNamespace(id=user_id))

    admin = SimpleNamespace(create_user=create_user)
    monkeypatch.setattr(database, "_pool", pool)
    monkeypatch.setattr(database, "_supabase", SimpleNamespace(auth=SimpleNamespace(admin=admin)))

    async def boot(**settings):
        for name in ("APP_ENV", "SEED_ADMIN_PASSWORD", "SEED_ADMIN_EMAIL"):
            monkeypatch.delenv(name, raising=False)
        start(**REAL, **settings)
        await seed_initial_admin_if_needed()
        await run_dev_seed()
        return created

    boot.roles = lambda: [row["role"] for row in pool.rows("auth_gateway.platform_role_assignments")]
    boot.pool = pool
    return boot


@pytest.mark.parametrize("settings", [{}, {"APP_ENV": "production"}, {"SEED_ADMIN_PASSWORD": "   "}, {"APP_ENV": "staging"}])
async def test_without_a_password_of_your_own_there_is_no_account(server, settings):
    assert await server(**settings) == [] and server.roles() == []


async def test_the_first_administrator_has_the_password_that_was_set(server):
    created = await server(SEED_ADMIN_PASSWORD="my-own-password", SEED_ADMIN_EMAIL=" Boss@Example.com ")
    assert [(user["email"], user["password"]) for user in created] == [("boss@example.com", "my-own-password")]
    assert server.roles() == ["SuperAdmin"]


async def test_a_restart_creates_no_second_one(server):
    for _ in range(2):
        created = await server(SEED_ADMIN_PASSWORD="my-own-password")
    assert len(created) == 1 and server.roles() == ["SuperAdmin"]


async def test_somebody_with_an_account_gets_only_the_role(server):
    server.pool.add_user(str(uuid.uuid4()), "boss@example.com")
    assert await server(SEED_ADMIN_PASSWORD="my-own-password", SEED_ADMIN_EMAIL="boss@example.com") == []
    assert server.roles() == ["SuperAdmin"]


async def test_the_accounts_for_development_need_an_empty_database(server):
    server.pool.add_user(str(uuid.uuid4()), "somebody@example.com")
    assert await server(APP_ENV="dev") == [] and server.roles() == []


# -- settings ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("secret", ["change-me-in-production", "dev-jwt-secret-change-me"])
def test_a_known_secret_is_refused_with_real_accounts(secret):
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, auth_provider="real", jwt_secret=secret, **_supabase())


@pytest.mark.parametrize("missing", ["supabase_url", "supabase_key", "supabase_service_role_key", "supabase_db_url"])
def test_what_is_missing_is_named(monkeypatch, missing):
    monkeypatch.delenv(missing.upper(), raising=False)
    with pytest.raises(ValidationError, match=missing.upper()) as refused:
        Settings(_env_file=None, auth_provider="real", jwt_secret=SECRET, **{**_supabase(), missing: ""})
    assert SECRET not in str(refused.value.errors()[0]["msg"])


def test_the_whole_configuration_is_accepted():
    assert Settings(_env_file=None, auth_provider="real", jwt_secret=SECRET, **_supabase()).signup_enabled


def _supabase() -> dict[str, str]:
    return {name.lower(): value for name, value in REAL.items() if name.startswith("SUPABASE")}

