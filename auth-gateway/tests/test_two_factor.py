"""Whoever switched the second factor on is not let in with the password alone, and a code counts once."""

import asyncio
import time
from datetime import timedelta

import jwt
import pyotp
import pytest

from app.config import get_settings
from app.features.auth import two_factor
from app.features.auth.two_factor import create_login_challenge
from app.utils import jwt_tokens
from tests.conftest import ANN, BOB, BOSS, PASSWORD

LOGIN = {"email": "ann@example.com", "password": PASSWORD}


@pytest.fixture
async def ann(real):
    """Ann, with the second factor on. Has her ``secret`` and ``codes``."""
    setup = (await real.by(ANN, "POST", "/auth/2fa/setup", password=PASSWORD)).json()
    real.secret, real.codes = setup["secret"], setup["recovery_codes"]
    real.code = lambda: pyotp.TOTP(real.secret).now()
    answer = await real.by(ANN, "POST", "/auth/2fa/verify-setup", code=real.code())
    assert answer.status_code == 200
    real.pool.db.execute("UPDATE auth_gateway.two_factor_settings SET last_totp_step = NULL")  # that was long ago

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
    other = (await ann.by(BOB, "POST", "/auth/2fa/setup", password=PASSWORD)).json()["recovery_codes"]
    assert (await ann.verify(other[0])).status_code == 401


async def test_a_setup_that_was_not_finished_asks_for_no_code(real):
    await real.by(ANN, "POST", "/auth/2fa/setup", password=PASSWORD)
    assert "access_token" in (await real.send("POST", "/auth/login", **LOGIN)).json()
    assert (await real.by(ANN, "POST", "/auth/2fa/verify-setup", code="abcdef")).status_code == 400
    assert (await real.by(ANN, "GET", "/auth/2fa/status")).json()["enabled"] is False


async def test_it_is_switched_on_only_with_the_password(real):
    """Else whoever has got hold of a token puts their own second factor there, and the owner is locked out."""
    for password in ("wrong", " ", PASSWORD + " "):
        answer = await real.by(ANN, "POST", "/auth/2fa/setup", password=password)
        assert (answer.status_code, answer.json()) == (400, {"detail": "Invalid password"})
    for body in ({}, {"password": ""}):
        assert (await real.by(ANN, "POST", "/auth/2fa/setup", **body)).status_code == 422
    assert real.pool.rows("auth_gateway.two_factor_settings") == [] == real.pool.rows("auth_gateway.recovery_codes")
    assert (await real.by(ANN, "POST", "/auth/2fa/setup", password=PASSWORD)).status_code == 200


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
    answer = await ann.verify(ann.code(), await create_login_challenge(ANN, time.time()))
    assert answer.status_code == 401 and "log in again" in answer.json()["detail"]


async def test_no_other_token_is_taken_for_the_challenge(ann):
    access = jwt_tokens.issue_access_token(
        user_id=ANN, username="ann", email="ann@example.com", platform_role=None, workflow_access=[],
    )
    content = jwt.decode(await ann.challenge(), options={"verify_signature": False})
    forged = jwt.encode(content, "another-secret-that-is-long-enough-1234", "HS256")
    unsigned = jwt.encode(content, None, "none")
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
    ann.has_role(ANN, "Admin")
    claims = {"sub": ANN, "username": "ann", "iat": int(time.time()), "auth_time": time.time(), "exp": int(time.time()) + 60}
    for purpose, status in (({"purpose": "something_new"}, 401), ({"purpose": None}, 401), ({}, 200)):
        token = jwt.encode(claims | purpose, get_settings().jwt_secret, "HS256")
        assert (await ann.send("GET", path, token)).status_code == status


async def test_a_new_setup_does_not_switch_it_off(ann):
    """Whoever has got hold of a token must not get rid of the second factor."""
    before = ann.pool.rows("auth_gateway.two_factor_settings"), ann.pool.rows("auth_gateway.recovery_codes")
    answer = await ann.by(ANN, "POST", "/auth/2fa/setup", password=PASSWORD)
    assert answer.status_code == 409 and "password" in answer.json()["detail"] and "secret" not in answer.json()
    assert "access_token" not in (await ann.send("POST", "/auth/login", **LOGIN)).json()
    assert before == (ann.pool.rows("auth_gateway.two_factor_settings"), ann.pool.rows("auth_gateway.recovery_codes"))


async def test_a_new_setup_is_possible_once_it_was_switched_off(ann):
    await ann.by(ANN, "DELETE", "/auth/2fa", password=PASSWORD)
    assert (await ann.by(ANN, "POST", "/auth/2fa/setup", password=PASSWORD)).status_code == 200


async def test_a_setup_that_was_not_finished_can_be_started_again(real):
    first = (await real.by(ANN, "POST", "/auth/2fa/setup", password=PASSWORD)).json()
    second = (await real.by(ANN, "POST", "/auth/2fa/setup", password=PASSWORD)).json()
    old, new = (pyotp.TOTP(setup["secret"]).now() for setup in (first, second))
    assert (await real.by(ANN, "POST", "/auth/2fa/verify-setup", code=old)).status_code == 400
    assert (await real.by(ANN, "POST", "/auth/2fa/verify-setup", code=new)).status_code == 200


# -- once, also for two at the same moment -----------------------------------------------------------------------------------------

async def test_a_number_counts_once(ann):
    code = ann.code()
    assert (await ann.verify(code)).status_code == 200
    assert (await ann.verify(code)).status_code == 401


async def test_a_number_from_before_the_last_one_does_not_count(ann):
    now = int(time.time())
    earlier, later = (pyotp.TOTP(ann.secret).at(now + seconds) for seconds in (0, 30))
    assert (await ann.verify(later)).status_code == 200
    assert (await ann.verify(earlier)).status_code == 401


async def test_the_number_of_the_setup_does_not_sign_in(real):
    setup = (await real.by(ANN, "POST", "/auth/2fa/setup", password=PASSWORD)).json()
    code = pyotp.TOTP(setup["secret"]).now()
    assert (await real.by(ANN, "POST", "/auth/2fa/verify-setup", code=code)).status_code == 200
    token = (await real.send("POST", "/auth/login", **LOGIN)).json()["challenge_token"]
    assert (await real.send("POST", "/auth/2fa/verify", challenge_token=token, code=code)).status_code == 401


@pytest.mark.parametrize("kind", ["number", "recovery code"])
async def test_two_at_once_count_once(ann, monkeypatch, kind):
    """Both have read the database before either writes to it."""
    code = ann.code() if kind == "number" else ann.codes[0]
    tokens = [await ann.challenge(), await ann.challenge()]
    both, fetch = asyncio.Barrier(2), ann.pool.fetch

    async def fetch_together(sql, *args):
        rows = await fetch(sql, *args)
        if "two_factor_settings" in sql or "recovery_codes" in sql:
            await both.wait()
        return rows

    monkeypatch.setattr(ann.pool, "fetch", fetch_together)
    answers = await asyncio.gather(*(ann.verify(code, token) for token in tokens))
    assert sorted(answer.status_code for answer in answers) == [200, 401]


# -- limits ------------------------------------------------------------------------------------------------------------------------

async def test_codes_cannot_be_tried_out(ann):
    token = await ann.challenge()
    body = {"challenge_token": token, "code": wrong(ann.code())}
    answers = [(await ann.call("POST", "/auth/2fa/verify", json=body)).status_code for _ in range(6)]
    assert answers == [401] * 5 + [429]


async def test_five_wrong_codes_end_the_challenge(ann):
    """From any number of addresses. The person then needs the password again, and gets in with it."""
    token = await ann.challenge()
    assert [(await ann.verify(wrong(ann.code()), token)).status_code for _ in range(5)] == [401] * 5
    answer = await ann.verify(ann.code(), token)
    assert answer.status_code == 401 and "sign in again with your password" in answer.json()["detail"]
    assert (await ann.verify(ann.code())).status_code == 200


async def test_ten_wrong_codes_within_an_hour_are_all_that_a_person_has(ann):
    for number in range(10):
        assert (await ann.verify(["wrong recovery", wrong(ann.code())][number % 2])).status_code == 401
    for code in (ann.code(), ann.codes[0]):
        answer = await ann.verify(code)
        assert answer.status_code == 429 and "in an hour" in answer.json()["detail"]
    ann.pool.later = timedelta(minutes=59)
    assert (await ann.verify(ann.codes[0])).status_code == 429
    ann.pool.later = timedelta(minutes=60)  # what was refused meanwhile does not make it longer
    assert (await ann.verify(ann.codes[0])).status_code == 200


async def test_many_wrong_codes_at_once_are_no_more_than_allowed(ann, monkeypatch):
    token, looked_at = await ann.challenge(), []
    monkeypatch.setattr(two_factor, "matching_step", lambda secret, code: looked_at.append(code))
    answers = await asyncio.gather(*(ann.verify("123456", token) for _ in range(30)))
    assert {answer.status_code for answer in answers} <= {401, 429} and 1 <= len(looked_at) <= 5


async def test_a_right_code_forgets_the_wrong_ones(ann):
    for _ in range(4):
        await ann.verify("wrong recovery")
    assert (await ann.verify(ann.codes[0])).status_code == 200
    assert ann.pool.rows("auth_gateway.wrong_codes") == []


async def test_without_the_password_nobody_is_locked_out(ann):
    """Neither with a made-up step between password and code, nor with one's own."""
    await ann.by(BOB, "POST", "/auth/2fa/setup", password=PASSWORD)
    own = await create_login_challenge(BOB, time.time())
    for token in ["made up", own] * 10:
        await ann.verify("wrong recovery", token)
    assert (await ann.verify(ann.code())).status_code == 200


async def test_a_reset_by_an_administrator_lets_the_person_in_again(ann):
    assert (await ann.by(BOB, "POST", f"/admin/users/{ANN}/reset-mfa", as_role="Viewer")).status_code == 403
    assert (await ann.by(BOSS, "POST", f"/admin/users/{ANN}/reset-mfa", as_role="Admin")).status_code == 200
    assert "access_token" in (await ann.send("POST", "/auth/login", **LOGIN)).json()
