"""Whoever switched the second factor on is not let in with the password alone, and a code counts once."""

import time

import jwt
import pyotp
import pytest

from app.config import get_settings
from app.features.auth.two_factor import create_login_challenge
from app.utils import jwt_tokens
from tests.conftest import ANN, BOB, PASSWORD

LOGIN = {"email": "ann@example.com", "password": PASSWORD}


@pytest.fixture
async def ann(real):
    """Ann, with the second factor on. Has her ``secret`` and ``codes``."""
    setup = (await real.by(ANN, "POST", "/auth/2fa/setup")).json()
    real.secret, real.codes = setup["secret"], setup["recovery_codes"]
    real.code = lambda: pyotp.TOTP(real.secret).now()
    answer = await real.by(ANN, "POST", "/auth/2fa/verify-setup", code=real.code())
    assert answer.status_code == 200

    async def challenge() -> str:
        return (await real.send("POST", "/auth/login", **LOGIN)).json()["challenge_token"]

    async def verify(code: str, token: str | None = None):
        return await real.send("POST", "/auth/2fa/verify", challenge_token=token or await challenge(), code=code)

    real.challenge, real.verify = challenge, verify
    return real


def wrong(code: str) -> str:
    return f"{(int(code) + 500_000) % 1_000_000:06d}"


async def test_the_password_alone_gives_no_token(ann):
    answer = await ann.send("POST", "/auth/login", **LOGIN)
    assert answer.status_code == 200 and set(answer.json()) == {"requires_2fa", "challenge_token"}


async def test_a_right_code_lets_in_with_the_present_rights(ann):
    answer = (await ann.verify(ann.code())).json()
    assert answer["user"]["id"] == ANN and answer["user"]["platform_role"] == "Viewer"
    assert jwt_tokens.decode_token(answer["access_token"])["sub"] == ANN


@pytest.mark.parametrize("code", [
    "000000x", " ", "0", "12345", "1234567", "a" * 10, "a" * 20, "é" * 20, "'; DROP TABLE x", "<b>1</b>",
])
async def test_a_wrong_code_lets_nobody_in(ann, code):
    answer = await ann.verify(code)
    assert answer.status_code == 401 and "access_token" not in answer.text


async def test_a_wrong_number_lets_nobody_in(ann):
    assert (await ann.verify(wrong(ann.code()))).status_code == 401


@pytest.mark.parametrize("code", ["", "a" * 21])
async def test_a_code_of_impossible_length_is_not_looked_up(ann, code):
    assert (await ann.verify(code)).status_code == 422


@pytest.mark.parametrize("steps,allowed", [(0, True), (-1, True), (-3, False), (3, False)])
async def test_a_code_is_good_for_its_moment_only(ann, steps, allowed):
    """One step of 30 seconds to each side, for clocks that differ."""
    code = pyotp.TOTP(ann.secret).at(int(time.time()) + steps * 30)
    assert (await ann.verify(code)).status_code == (200 if allowed else 401)


async def test_a_recovery_code_counts_once(ann):
    assert (await ann.verify(ann.codes[0])).status_code == 200
    assert (await ann.verify(ann.codes[0])).status_code == 401
    assert (await ann.verify(ann.codes[1])).status_code == 200
    assert (await ann.by(ANN, "GET", "/auth/2fa/status")).json() == {"enabled": True, "recovery_codes_remaining": 6}


async def test_the_codes_and_the_secret_are_not_stored_readable(ann):
    stored = str(ann.pool.rows("auth_gateway.recovery_codes")) + str(ann.pool.rows("auth_gateway.two_factor_settings"))
    assert ann.secret not in stored and not [code for code in ann.codes if code in stored]


async def test_new_recovery_codes_end_the_old_ones(ann):
    assert (await ann.by(ANN, "POST", "/auth/2fa/regenerate-recovery-codes", password="wrong")).status_code == 400
    answer = await ann.by(ANN, "POST", "/auth/2fa/regenerate-recovery-codes", password=PASSWORD)
    assert len(answer.json()["recovery_codes"]) == 8
    assert (await ann.verify(ann.codes[0])).status_code == 401
    assert (await ann.verify(answer.json()["recovery_codes"][0])).status_code == 200


async def test_a_recovery_code_of_somebody_else_does_not_count(ann):
    other = (await ann.by(BOB, "POST", "/auth/2fa/setup")).json()["recovery_codes"]
    assert (await ann.verify(other[0])).status_code == 401


async def test_a_setup_that_was_not_finished_asks_for_no_code(real):
    await real.by(ANN, "POST", "/auth/2fa/setup")
    assert "access_token" in (await real.send("POST", "/auth/login", **LOGIN)).json()
    assert (await real.by(ANN, "POST", "/auth/2fa/verify-setup", code="abcdef")).status_code == 400
    assert (await real.by(ANN, "GET", "/auth/2fa/status")).json()["enabled"] is False


async def test_nothing_is_confirmed_without_a_setup(real):
    assert (await real.by(ANN, "POST", "/auth/2fa/verify-setup", code="123456")).status_code == 400


async def test_it_is_switched_off_only_with_the_password(ann):
    for password in ("wrong", " ", PASSWORD + " "):
        assert (await ann.by(ANN, "DELETE", "/auth/2fa", password=password)).status_code == 400
    assert (await ann.by(ANN, "GET", "/auth/2fa/status")).json()["enabled"] is True
    assert (await ann.by(ANN, "DELETE", "/auth/2fa", password=PASSWORD)).status_code == 200
    assert "access_token" in (await ann.send("POST", "/auth/login", **LOGIN)).json()
    assert ann.pool.rows("auth_gateway.recovery_codes") == []


# -- the token between password and code ------------------------------------------------------------------------------------------

async def test_the_challenge_lasts_five_minutes(ann, monkeypatch):
    claims = jwt.decode(await ann.challenge(), options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] == 300
    monkeypatch.setattr(get_settings(), "otp_expiry_minutes", 0)  # it ends exactly now
    answer = await ann.verify(ann.code(), await create_login_challenge(ANN))
    assert answer.status_code == 401 and "log in again" in answer.json()["detail"]


async def test_no_other_token_is_taken_for_the_challenge(ann):
    access = jwt_tokens.issue_access_token(
        user_id=ANN, username="ann", email="ann@example.com", platform_role=None, workflow_access=[],
    )
    forged = jwt.encode({"sub": ANN, "purpose": "2fa_challenge"}, "another-secret-that-is-long-enough-1234", "HS256")
    unsigned = jwt.encode({"sub": ANN, "purpose": "2fa_challenge"}, None, "none")
    for token in (access, forged, unsigned, "x", "a.b.c"):
        assert (await ann.verify(ann.code(), token)).status_code == 401


async def test_the_challenge_cannot_be_exchanged_for_an_access_token(ann):
    """Else the password alone is enough after all."""
    answer = await ann.send("GET", "/auth/me", await ann.challenge())
    assert answer.status_code == 401


@pytest.mark.parametrize("path", ["/auth/2fa/status", "/admin/users"])
async def test_the_challenge_is_no_access_token(ann, path):
    assert (await ann.send("GET", path, await ann.challenge())).status_code == 401


@pytest.mark.parametrize("path", ["/auth/me", "/auth/2fa/status", "/admin/users"])
async def test_a_token_for_any_other_purpose_is_no_access_token(ann, path):
    claims = {"sub": ANN, "username": "ann", "platform_role": "Admin", "exp": int(time.time()) + 60}
    for purpose, status in (({"purpose": "something_new"}, 401), ({"purpose": None}, 401), ({}, 200)):
        token = jwt.encode(claims | purpose, get_settings().jwt_secret, "HS256")
        assert (await ann.send("GET", path, token)).status_code == status


@pytest.mark.xfail(strict=True, reason="known fault: a new setup replaces the one in use, and asks for no password")
async def test_a_new_setup_does_not_switch_it_off(ann):
    """Whoever has got hold of a token must not get rid of the second factor."""
    await ann.by(ANN, "POST", "/auth/2fa/setup")
    assert "access_token" not in (await ann.send("POST", "/auth/login", **LOGIN)).json()


@pytest.mark.xfail(strict=True, reason="known fault: the same number is taken again within its 90 seconds")
async def test_a_number_counts_once(ann):
    code = ann.code()
    assert (await ann.verify(code)).status_code == 200
    assert (await ann.verify(code)).status_code == 401


# -- limits ------------------------------------------------------------------------------------------------------------------------

async def test_codes_cannot_be_tried_out(ann):
    token = await ann.challenge()
    body = {"challenge_token": token, "code": wrong(ann.code())}
    answers = [(await ann.call("POST", "/auth/2fa/verify", json=body)).status_code for _ in range(6)]
    assert answers == [401] * 5 + [429]


async def test_a_reset_by_an_administrator_lets_the_person_in_again(ann):
    assert (await ann.by(ANN, "POST", f"/admin/users/{ANN}/reset-mfa", as_role="Viewer")).status_code == 403
    assert (await ann.by(ANN, "POST", f"/admin/users/{ANN}/reset-mfa", as_role="Admin")).status_code == 200
    assert "access_token" in (await ann.send("POST", "/auth/login", **LOGIN)).json()
