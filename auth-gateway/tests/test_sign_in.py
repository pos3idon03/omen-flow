"""Who is let in, what a token says, and which routes are for administrators only."""

import os
import time
from unittest import mock

import jwt
import pytest

from app.config import get_settings
from app.main import create_app
from app.utils import jwt_tokens
from tests.conftest import ANN, BOB, BOSS, PASSWORD, REAL

SECRET = "made-up-secret-that-is-long-enough-for-hs256"
OPEN = {
    ("GET", "/health"), ("POST", "/auth/signup"), ("POST", "/auth/login"), ("POST", "/auth/2fa/verify"),
    ("POST", "/auth/forgot-password"), ("POST", "/auth/reset-password"),
    ("GET", "/auth/avatars/{file_name}"),  # an <img> sends no token. The name is the id of the person
}


def claims(**more) -> dict:
    return {"sub": ANN, "username": "ann", "email": "ann@example.com", "platform_role": "Admin", **more}


def routes() -> list[tuple[str, str]]:
    """Every route, as the gateway itself lists them."""
    with mock.patch.dict(os.environ, {**REAL, "JWT_SECRET": SECRET}):
        get_settings.cache_clear()
        paths = create_app().openapi()["paths"]
    get_settings.cache_clear()
    return sorted((method.upper(), path) for path, methods in paths.items() for method in methods)


ROUTES = routes()


# -- signing in ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("email", ["ann@example.com", " ANN@example.com "])
async def test_the_right_password_lets_in(real, email):
    answer = (await real.send("POST", "/auth/login", email=email, password=PASSWORD)).json()
    assert answer["user"]["id"] == ANN and answer["user"]["platform_role"] == "Viewer"


async def test_a_wrong_password_and_an_unknown_person_get_the_same_answer(real):
    answers = [
        await real.send("POST", "/auth/login", email=email, password=password) for email, password in (
            ("ann@example.com", "wrong"), ("ann@example.com", ""), ("ann@example.com", PASSWORD + " "),
            ("nobody@example.com", PASSWORD), ("", ""), ("ann@example.com\0", PASSWORD), ("Ω" * 10_000, "Ω"),
        )
    ]
    assert {(a.status_code, a.text) for a in answers} == {(401, '{"detail":"Invalid credentials"}')}


async def test_without_a_password_nobody_is_let_in(real):
    real.pool.db.execute("UPDATE auth.users SET encrypted_password = NULL WHERE id = ?", (ANN,))
    answer = await real.send("POST", "/auth/login", email="ann@example.com", password=PASSWORD)
    assert (answer.status_code, answer.text) == (401, '{"detail":"Invalid credentials"}')


async def test_a_sign_in_is_noted_and_a_failed_one_is_not(real):
    await real.send("POST", "/auth/login", email="ann@example.com", password="wrong")
    assert real.user("ann@example.com")["last_sign_in_at"] is None
    await real.send("POST", "/auth/login", email="ann@example.com", password=PASSWORD)
    assert real.user("ann@example.com")["last_sign_in_at"] is not None


async def test_mock_accounts_are_compared_in_full(start):
    call = start()
    for email, password in (("admin@local", "admin12"), ("admin@local", ""), ("", ""), ("admin", "ADMIN123")):
        assert (await call("POST", "/auth/login", json={"email": email, "password": password})).status_code == 401


# -- tokens ----------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("token", [
    jwt.encode(claims(), "another-secret-that-is-long-enough-1234", "HS256"),
    jwt.encode(claims(), None, "none"),
    jwt.encode(claims(exp=int(time.time()) - 1), SECRET, "HS256"),
    "x", "a.b.c", " ",
], ids=["another secret", "unsigned", "expired", "no token", "three parts", "a space"])
@pytest.mark.parametrize("path", ["/auth/me", "/admin/users"])
async def test_a_token_that_is_not_ours_is_refused(real, token, path):
    assert (await real.send("GET", path, token)).status_code == 401


@pytest.mark.parametrize("settings,minutes", [({}, 15), ({"ACCESS_TOKEN_MINUTES": "3"}, 3)])
async def test_a_token_lasts_as_long_as_is_set(start, settings, minutes):
    """The backend trusts it without asking, so this is how long somebody can go on who lost their role."""
    start(**settings)
    token = jwt_tokens.issue_access_token(user_id=ANN, username="", email="", platform_role=None, workflow_access=[])
    content = jwt_tokens.decode_token(token)
    assert content["exp"] - content["iat"] == minutes * 60


async def test_the_present_rights_replace_those_in_the_token(real):
    """The token says Admin, the database says otherwise by now."""
    token = real.token(BOB, "Admin")
    answer = (await real.send("GET", "/auth/me", token)).json()
    assert answer["user"]["platform_role"] is None
    assert jwt_tokens.decode_token(answer["access_token"])["platform_role"] is None
    assert (await real.send("GET", "/admin/platform-roles", token)).status_code == 403


async def test_a_deleted_person_is_signed_out(real):
    await real.by(BOSS, "DELETE", f"/admin/users/{ANN}", as_role="Admin")
    assert (await real.by(ANN, "GET", "/auth/me")).status_code == 401


# -- every route -----------------------------------------------------------------------------------------------------------------------

def test_there_are_routes():
    assert len(ROUTES) > 25 and OPEN <= set(ROUTES)


@pytest.mark.parametrize("method,path", [r for r in ROUTES if r not in OPEN], ids="{0[0]} {0[1]}".format)
async def test_nothing_else_is_open_to_visitors(real, method, path):
    assert (await real.send(method, path.replace("{user_id}", ANN).replace("{assignment_id}", ANN))).status_code == 401


@pytest.mark.parametrize("role", [None, "", "Viewer", "Builder", "admin", "Owner"])
@pytest.mark.parametrize("method,path", [r for r in ROUTES if r[1].startswith("/admin")], ids="{0[0]} {0[1]}".format)
async def test_people_and_roles_are_for_administrators(real, method, path, role):
    real.has_role(ANN, role)
    before = real.pool.rows("auth_gateway.platform_role_assignments"), real.pool.rows("auth.users")
    path = path.replace("{user_id}", BOB).replace("{assignment_id}", before[0][0]["id"])
    assert (await real.by(ANN, method, path, as_role=role)).status_code == 403
    assert (real.pool.rows("auth_gateway.platform_role_assignments"), real.pool.rows("auth.users")) == before


# -- what administrators do --------------------------------------------------------------------------------------------------------------

async def test_a_role_counts_from_the_next_look_on(real):
    waiting = real.token(BOB)  # signed in, but without a role there was nothing to see
    given = await real.by(BOSS, "POST", "/admin/platform-roles", as_role="Admin", user_id=BOB, role="Builder")
    assert given.status_code == 200
    assert (await real.send("GET", "/auth/me", waiting)).json()["user"]["platform_role"] == "Builder"
    await real.by(BOSS, "DELETE", f"/admin/platform-roles/{given.json()['id']}", as_role="Admin")
    assert (await real.by(BOB, "GET", "/auth/me")).json()["user"]["platform_role"] is None


@pytest.mark.parametrize("value,status", [
    ("Builder", 200), ("SuperAdmin", 200), ("builder", 422), ("Owner", 422), ("", 422), (None, 422),
])
async def test_only_known_roles_can_be_given(real, value, status):
    assignment = real.pool.rows("auth_gateway.platform_role_assignments")[0]
    answer = await real.by(BOSS, "PATCH", f"/admin/platform-roles/{assignment['id']}", as_role="SuperAdmin", role=value)
    assert answer.status_code == status
    now = (await real.by(assignment["user_id"], "GET", "/auth/me")).json()["user"]["platform_role"]
    assert now == (value if status == 200 else "Viewer")


async def test_the_workflows_of_a_person_are_replaced_as_a_whole(real):
    async def give(*names: str) -> set[str]:
        answer = await real.by(
            BOSS, "PUT", f"/admin/users/{ANN}/workflow-access", as_role="Admin",
            workflows=[{"workflow_id": name, "workflow_name": name} for name in names],
        )
        assert answer.status_code == 200
        return {row["workflow_id"] for row in answer.json()}

    assert await give("a", "a", "b") == {"a", "b"}
    assert (await real.by(BOB, "GET", "/auth/me")).json()["user"]["workflow_access"] == []
