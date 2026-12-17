"""Sign-up can be closed, so that only an administrator adds people, and the gateway keeps no password itself."""

import pytest

from tests.conftest import ANN, BOB, BOSS

BODY = {"username": "eve", "email": "Eve@Example.com", "password": "a-long-password-1"}


def sign_up(real, **changes):
    return real.send("POST", "/auth/signup", **{**BODY, **changes})


async def test_closed_sign_up_creates_no_account(real, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "signup_enabled", False)
    answer = await sign_up(real)
    assert answer.status_code == 403 and "administrator" in answer.json()["detail"]
    assert real.user("eve@example.com") is None


async def test_sign_up_is_open_unless_it_is_closed(real):
    answer = await sign_up(real)
    assert answer.status_code == 200 and answer.json()["user"]["email"] == "eve@example.com"
    signed_in = await real.send("POST", "/auth/login", email="eve@example.com", password=BODY["password"])
    assert signed_in.json()["user"]["id"] == answer.json()["user"]["id"]


async def test_the_address_is_kept_in_small_letters_and_the_password_only_as_a_hash(real):
    await sign_up(real)
    stored = real.user("eve@example.com")
    assert BODY["password"] not in stored["encrypted_password"] and stored["encrypted_password"].startswith("$2")
    assert real.password_is("eve@example.com", BODY["password"])


@pytest.mark.parametrize("taken", [{"email": "ann@example.com"}, {"email": "ANN@example.com"}, {"username": "ann"}])
async def test_an_address_or_name_that_is_taken(real, taken):
    answer = await sign_up(real, **taken)
    assert (answer.status_code, answer.json()) == (400, {"detail": "Invalid request"})
    assert len(real.pool.rows("auth.users")) == 3


async def test_a_password_that_bcrypt_cannot_take(real):
    answer = await sign_up(real, password="p" * 73)
    assert answer.status_code == 400 and "72" in answer.json()["detail"] and real.user("eve@example.com") is None


# -- by an administrator ---------------------------------------------------------------------------------------------------------

async def test_an_administrator_adds_somebody_who_then_sets_a_password(real):
    answer = await real.by(BOSS, "POST", "/admin/users", as_role="Admin", username="eve", email="Eve@Example.com")
    assert answer.status_code == 201
    assert answer.json() == {"id": answer.json()["id"], "username": "eve", "email": "eve@example.com"}
    assert real.user("eve@example.com")["encrypted_password"].startswith("$2"), "a password that nobody knows"


@pytest.mark.parametrize("taken", [{"email": "ann@example.com"}, {"username": "ann"}])
async def test_an_administrator_cannot_add_somebody_twice(real, taken):
    answer = await real.by(BOSS, "POST", "/admin/users", as_role="Admin", **{"username": "eve", "email": "eve@example.com", **taken})
    assert answer.status_code == 400 and len(real.pool.rows("auth.users")) == 3


async def test_an_administrator_deletes_somebody(real):
    assert (await real.by(BOSS, "DELETE", f"/admin/users/{real.user('bob@example.com')['id']}", as_role="Admin")).status_code == 204
    assert real.user("bob@example.com") is None


async def test_what_belongs_to_somebody_goes_with_them(real):
    """Roles, workflows, second factor, codes and sign-ins: nothing of a deleted person stays behind."""
    tables = {
        "workflow_role_assignments": "workflow_id", "two_factor_settings": "totp_secret_encrypted",
        "recovery_codes": "code_hash", "verification_codes": "code", "sign_ins": "valid_from", "wrong_codes": "challenge_id",
    }
    for who in (ANN, BOB):
        for table, column in tables.items():
            real.pool.db.execute(f"INSERT INTO auth_gateway.{table} (user_id, {column}) VALUES (?, 'x')", (who,))
    assert (await real.by(BOSS, "DELETE", f"/admin/users/{ANN}", as_role="Admin")).status_code == 204
    for table in [*tables, "platform_role_assignments"]:
        assert ANN not in {row["user_id"] for row in real.pool.rows(f"auth_gateway.{table}")}, table
    assert {row["user_id"] for row in real.pool.rows("auth_gateway.recovery_codes")} == {BOB}, "those of others stay"
