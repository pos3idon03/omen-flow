"""The backend asks what ONE user may do now. Only it can, with a key of its own."""

import json
import logging
from uuid import UUID

import httpx
import pytest

from app.dal import database, role_dal, user_dal

KEY = "made-up-service-key"
ANN = "00000000-0000-0000-0000-00000000000a"
BOB = "00000000-0000-0000-0000-00000000000b"
NOBODY = "00000000-0000-0000-0000-0000000000ff"
ACCESS = [{"workflow_id": "wf-1", "workflow_name": "Invoices", "access_level": "Executor"}]
MOCK = json.dumps([
    {"id": ANN, "username": "ann", "password": "pw", "email": "ann@local", "platform_role": "Viewer", "workflow_access": ACCESS},
    {"username": "bob", "id": BOB, "password": "pw", "platform_role": "Admin"},
])
REAL = {
    "AUTH_PROVIDER": "real", "SUPABASE_URL": "https://x.example", "SUPABASE_KEY": "made-up",
    "SUPABASE_SERVICE_ROLE_KEY": "made-up", "SUPABASE_DB_URL": "postgresql://made-up",
}
NO_RIGHTS = {"platform_role": None, "workflow_access": []}


def ask(call, user: str = ANN, key: str | None = KEY, visitor: str = "172.20.0.4"):
    return call("GET", f"/internal/users/{user}/rights", visitor, headers={} if key is None else {"X-Service-Key": key})


@pytest.fixture
def tables(monkeypatch):
    """The rows of a real gateway: {user id: (role, access)}."""
    rows: dict[str, tuple] = {ANN: ("Viewer", ACCESS)}

    class Pool:
        def acquire(self):
            return self

        async def __aenter__(self):
            return "connection"

        async def __aexit__(self, *_exc):
            return None

    async def user(conn, user_id: UUID):
        return object() if str(user_id) in rows else None

    async def role(conn, user_id: UUID):
        return rows[str(user_id)][0]

    async def access(conn, user_id: UUID):
        return rows[str(user_id)][1]

    monkeypatch.setattr(database, "_pool", Pool())
    monkeypatch.setattr(user_dal, "get_user_by_id", user)
    monkeypatch.setattr(role_dal, "get_platform_role_for_user", role)
    monkeypatch.setattr(role_dal, "list_workflow_access_for_user", access)
    return rows


# -- the answer -----------------------------------------------------------------------------------------------------------------

async def test_mock_mode_reads_the_mock_users(start):
    call = start(AUTH_SERVICE_KEY=KEY, MOCK_USERS_JSON=MOCK)
    answer = await ask(call)
    assert answer.status_code == 200
    # No name, no address, no token, and no name of a workflow.
    assert answer.json() == {
        "platform_role": "Viewer", "workflow_access": [{"workflow_id": "wf-1", "access_level": "Executor"}],
    }
    assert (await ask(call, BOB)).json() == {"platform_role": "Admin", "workflow_access": []}


async def test_real_mode_reads_the_database_every_time(start, tables):
    call = start(AUTH_SERVICE_KEY=KEY, **REAL)
    assert (await ask(call)).json() == {
        "platform_role": "Viewer", "workflow_access": [{"workflow_id": "wf-1", "access_level": "Executor"}],
    }
    tables[ANN] = ("Viewer", [])
    assert (await ask(call)).json() == {"platform_role": "Viewer", "workflow_access": []}


@pytest.mark.parametrize("user", [NOBODY, "dev-local-user"])
@pytest.mark.parametrize("settings", [{"MOCK_USERS_JSON": MOCK}, REAL], ids=["mock", "real"])
async def test_an_unknown_user_has_no_rights(start, tables, settings, user):
    answer = await ask(start(AUTH_SERVICE_KEY=KEY, **settings), user)
    assert (answer.status_code, answer.json()) == (200, NO_RIGHTS)


# -- the key --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("key", [None, "", "wrong", KEY + "x", "café"])
async def test_a_wrong_or_missing_key_is_refused(start, caplog, key):
    call = start(AUTH_SERVICE_KEY=KEY, MOCK_USERS_JSON=MOCK)
    with caplog.at_level(logging.INFO):
        sent = None if key is None else key.encode("latin-1")
        answer = await ask(call, key=sent)
    assert answer.status_code == 403
    assert "platform_role" not in answer.text
    [line] = [r for r in caplog.records if r.name.startswith("app.") and r.levelno == logging.WARNING]
    assert "172.20.0.4" in line.getMessage()
    assert not key or key not in caplog.text
    assert KEY not in caplog.text


async def test_the_key_for_tokens_is_not_the_key_for_this(start):
    call = start(AUTH_SERVICE_KEY=KEY, MOCK_USERS_JSON=MOCK, JWT_SECRET="made-up-secret-that-is-long-enough-for-hs256")
    assert (await ask(call, key="made-up-secret-that-is-long-enough-for-hs256")).status_code == 403


async def test_wrong_keys_are_limited_and_the_backend_is_not(start):
    call = start(AUTH_SERVICE_KEY=KEY, MOCK_USERS_JSON=MOCK)
    assert {(await ask(call)).status_code for _ in range(30)} == {200}
    guesses = [(await ask(call, key=f"guess-{n}", visitor="203.0.113.9")).status_code for n in range(11)]
    assert guesses == [403] * 10 + [429]
    # Guessing on finds nothing out, and the backend, which has another address, goes on.
    assert (await ask(call, visitor="203.0.113.9")).status_code == 429
    assert (await ask(call)).status_code == 200


@pytest.mark.parametrize("configured", ["", "  "])
@pytest.mark.parametrize("key", [None, "", "  ", KEY])
async def test_without_a_key_there_is_no_such_route(start, configured, key):
    call = start(AUTH_SERVICE_KEY=configured, MOCK_USERS_JSON=MOCK)
    answer, unknown = await ask(call, key=key), await call("GET", "/internal/nothing")
    assert (answer.status_code, answer.text) == (unknown.status_code, unknown.text)
    assert answer.status_code == 404
    assert (await call("POST", f"/internal/users/{ANN}/rights")).status_code == 404
    login = await call("POST", "/auth/login", json={"email": "ann@local", "password": "pw"})
    assert login.status_code == 200  # all the rest works


async def test_the_api_documentation_does_not_name_it(start):
    documentation: httpx.Response = await start(AUTH_SERVICE_KEY=KEY)("GET", "/openapi.json")
    assert documentation.status_code == 200
    assert "internal" not in documentation.text and "rights" not in documentation.text.lower()
