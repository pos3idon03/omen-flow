"""A new server has no account with a password that anybody could know, and it does not start half configured."""

import uuid

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.dal import database
from app.features.auth.credentials import verify_credentials
from app.features.bootstrap.seed_admin import seed_initial_admin_if_needed
from app.features.seeder import run_dev_seed
from tests.conftest import REAL
from tests.fake_postgres import FakePostgres

SECRET = "made-up-secret-that-is-long-enough-for-hs256"


@pytest.fixture
def server(start, monkeypatch):
    """A real gateway over an empty database. Returns the emails of the accounts it created."""
    pool = FakePostgres()
    monkeypatch.setattr(database, "_pool", pool)
    known = {row["email"] for row in pool.rows("auth.users")}

    async def boot(**settings):
        for name in ("APP_ENV", "SEED_ADMIN_PASSWORD", "SEED_ADMIN_EMAIL"):
            monkeypatch.delenv(name, raising=False)
        start(**REAL, **settings)
        await seed_initial_admin_if_needed()
        await run_dev_seed()
        return sorted(row["email"] for row in pool.rows("auth.users") if row["email"] not in known)

    def add_user(email):
        pool.add_user(str(uuid.uuid4()), email)
        known.add(email)

    boot.roles = lambda: [row["role"] for row in pool.rows("auth_gateway.platform_role_assignments")]
    boot.pool, boot.add_user = pool, add_user
    return boot


@pytest.mark.parametrize("settings", [{}, {"APP_ENV": "production"}, {"SEED_ADMIN_PASSWORD": "   "}, {"APP_ENV": "staging"}])
async def test_without_a_password_of_your_own_there_is_no_account(server, settings):
    assert await server(**settings) == [] and server.roles() == []


async def test_the_first_administrator_has_the_password_that_was_set(server):
    created = await server(SEED_ADMIN_PASSWORD="my-own-password", SEED_ADMIN_EMAIL=" Boss@Example.com ")
    assert created == ["boss@example.com"] and server.roles() == ["SuperAdmin"]
    assert (await verify_credentials("boss@example.com", "my-own-password")).email == "boss@example.com"


async def test_a_restart_creates_no_second_one(server):
    for _ in range(2):
        created = await server(SEED_ADMIN_PASSWORD="my-own-password")
    assert created == ["admin@admin.com"] and server.roles() == ["SuperAdmin"]


async def test_somebody_with_an_account_gets_only_the_role(server):
    server.add_user("boss@example.com")
    assert await server(SEED_ADMIN_PASSWORD="my-own-password", SEED_ADMIN_EMAIL="boss@example.com") == []
    assert server.roles() == ["SuperAdmin"]


async def test_the_accounts_for_development_need_an_empty_database(server):
    server.add_user("somebody@example.com")
    assert await server(APP_ENV="dev") == [] and server.roles() == []


# -- settings ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("secret", ["change-me-in-production", "dev-jwt-secret-change-me"])
def test_a_known_secret_is_refused_with_real_accounts(secret):
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, auth_provider="real", jwt_secret=secret, auth_db_url=REAL["AUTH_DB_URL"])


def test_the_database_is_required_with_real_accounts(monkeypatch):
    monkeypatch.delenv("AUTH_DB_URL", raising=False)
    with pytest.raises(ValidationError, match="AUTH_DB_URL") as refused:
        Settings(_env_file=None, auth_provider="real", jwt_secret=SECRET, auth_db_url="")
    assert SECRET not in str(refused.value.errors()[0]["msg"])
    assert Settings(_env_file=None, auth_provider="mock", auth_db_url=""), "mock accounts need no database"


def test_the_whole_configuration_is_accepted():
    assert Settings(_env_file=None, auth_provider="real", jwt_secret=SECRET, auth_db_url=REAL["AUTH_DB_URL"]).signup_enabled
