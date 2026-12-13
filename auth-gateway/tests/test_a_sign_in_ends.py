"""A sign-in ends: after its time, and at once when the password, the second factor or the role changes."""

import time
from datetime import timedelta

import jwt
import pyotp
import pytest

from app.dal import sign_in_dal
from app.features.auth import supabase_auth
from app.utils import jwt_tokens
from tests.conftest import ANN, BOB, BOSS, PASSWORD, REAL

SECRET = "made-up-secret-that-is-long-enough-for-hs256"
NEW = "another-password-2"


def login(real, password: str = PASSWORD):
    return real.send("POST", "/auth/login", email="ann@example.com", password=password)


@pytest.fixture
async def devices(real):
    """Two devices on which Ann is signed in, and ``counts`` to ask whether a token still does."""
    real.phone, real.laptop = [(await login(real)).json()["access_token"] for _ in range(2)]

    async def counts(token: str) -> bool:
        """The same for renewing it as for using it at the gateway."""
        answers = [(await real.send("GET", path, token)).status_code for path in ("/auth/me", "/auth/2fa/status")]
        assert answers in ([200, 200], [401, 401])
        return answers[0] == 200

    real.counts = counts
    return real


# -- its time ------------------------------------------------------------------------------------------------------------

async def test_renewing_does_not_make_it_longer(real):
    began = real.token(ANN, ago=timedelta(days=6, hours=23, minutes=55))
    content = jwt_tokens.decode_token(began)
    assert 290 <= content["exp"] - time.time() <= 300, "a token does not outlast the sign-in"
    renewed = (await real.send("GET", "/auth/me", began)).json()["access_token"]
    assert jwt_tokens.decode_token(renewed)["auth_time"] == content["auth_time"]
    assert jwt_tokens.decode_token(renewed)["exp"] == content["exp"]


@pytest.mark.parametrize("settings", [{}, REAL], ids=["mock", "real"])
@pytest.mark.parametrize("days,ago,status", [
    ("7", timedelta(days=7), 401), ("7", timedelta(days=6, hours=23), 200), ("1", timedelta(days=1), 401),
])
async def test_it_ends_after_the_days_that_are_set(real, start, settings, days, ago, status):
    call = start(**settings, JWT_EXPIRE_DAYS=days)
    answer = await call("GET", "/auth/me", headers={"Authorization": f"Bearer {real.token(ANN, ago=ago)}"})
    assert answer.status_code == status and (status == 200 or "sign in again" in answer.json()["detail"])


async def test_the_next_morning_a_token_that_ran_out_is_renewed(real):
    """With the app closed nobody renews it. It is good for nothing else."""
    evening = jwt.encode({**jwt_tokens.decode_token(real.token(ANN)), "exp": int(time.time()) - 8 * 3600}, SECRET, "HS256")
    assert (await real.send("GET", "/auth/2fa/status", evening)).status_code == 401
    answer = await real.send("GET", "/auth/me", evening)
    assert answer.status_code == 200 and jwt_tokens.decode_token(answer.json()["access_token"])["exp"] > time.time() + 800


@pytest.mark.parametrize("days,status", [(6, 200), (8, 401)])
async def test_a_token_from_before_the_update_counts_from_when_it_was_made(real, days, status):
    made = int(time.time()) - days * 24 * 3600
    old = {"sub": ANN, "username": "ann", "email": "ann@example.com", "iat": made, "exp": made + 30 * 24 * 3600}
    assert (await real.send("GET", "/auth/me", jwt.encode(old, SECRET, "HS256"))).status_code == status


# -- the password --------------------------------------------------------------------------------------------------------

async def test_a_new_password_ends_the_others_and_this_device_goes_on(devices):
    answer = await devices.send("POST", "/auth/change-password", devices.laptop, old_password=PASSWORD, new_password=NEW)
    assert answer.status_code == 200
    assert not await devices.counts(devices.phone)
    assert not await devices.counts(devices.laptop), "a copy of it would go on too"
    assert await devices.counts(answer.json()["access_token"])
    assert await devices.counts((await login(devices, NEW)).json()["access_token"])


async def test_a_password_that_was_not_changed_ends_nothing(devices):
    answer = await devices.send("POST", "/auth/change-password", devices.laptop, old_password="wrong", new_password=NEW)
    assert answer.status_code == 400 and "access_token" not in answer.json()
    assert await devices.counts(devices.phone) and await devices.counts(devices.laptop)


async def test_a_reset_by_mail_ends_all(devices):
    await devices.send("POST", "/auth/forgot-password", email="ann@example.com")
    assert await devices.counts(devices.phone), "to ask for a link ends nothing: anybody can"
    link = devices.mail[-1][1].partition("?token=")[2]
    assert (await devices.send("POST", "/auth/reset-password", token=link, new_password=NEW)).status_code == 200
    assert not await devices.counts(devices.phone)


async def test_a_sign_in_with_the_old_password_at_the_same_moment_does_not_count(real, monkeypatch):
    check = supabase_auth.verify_credentials

    async def then_it_is_changed(email, password):
        found = await check(email, password)
        monkeypatch.setattr("app.routes.auth.verify_credentials", check)
        answer = await real.by(ANN, "POST", "/auth/change-password", old_password=PASSWORD, new_password=NEW)
        assert answer.status_code == 200
        return found

    monkeypatch.setattr("app.routes.auth.verify_credentials", then_it_is_changed)
    assert (await login(real)).status_code == 401


@pytest.mark.parametrize("way", ["change", "reset"])
@pytest.mark.parametrize("fails_at", [1, 2])
async def test_no_old_sign_in_is_left_when_the_database_fails_on_the_way(devices, monkeypatch, way, fails_at):
    """Either the password stays as it was, or the sign-ins from before it have ended."""
    end_all, calls = sign_in_dal.end_all, []

    async def fails(conn, user_id):
        calls.append(user_id)
        if len(calls) == fails_at:
            raise OSError("the database is gone")
        return await end_all(conn, user_id)

    await devices.send("POST", "/auth/forgot-password", email="ann@example.com")
    link = devices.mail[-1][1].partition("?token=")[2]
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(sign_in_dal, "end_all", fails)
        if way == "change":
            await devices.send("POST", "/auth/change-password", devices.laptop, old_password=PASSWORD, new_password=NEW)
        else:
            await devices.send("POST", "/auth/reset-password", token=link, new_password=NEW)
    is_changed = devices.passwords["ann@example.com"][1] == NEW
    assert is_changed is (fails_at == 2) and await devices.counts(devices.phone) is not is_changed


async def test_the_others_stay_signed_in(devices):
    of_bob = devices.token(BOB)
    await devices.send("POST", "/auth/change-password", devices.laptop, old_password=PASSWORD, new_password=NEW)
    assert await devices.counts(of_bob)


# -- the second factor ---------------------------------------------------------------------------------------------------

async def test_the_second_factor_ends_the_others_when_it_goes_on_and_off(devices):
    secret = (await devices.send("POST", "/auth/2fa/setup", devices.laptop, password=PASSWORD)).json()["secret"]
    assert await devices.counts(devices.phone), "nothing has changed yet"
    on = await devices.send("POST", "/auth/2fa/verify-setup", devices.laptop, code=pyotp.TOTP(secret).now())
    assert not await devices.counts(devices.phone) and not await devices.counts(devices.laptop)
    laptop = on.json()["access_token"]
    assert await devices.counts(laptop)

    off = await devices.call(
        "DELETE", "/auth/2fa", headers={"Authorization": f"Bearer {laptop}"}, json={"password": PASSWORD},
    )
    assert off.status_code == 200 and not await devices.counts(laptop)
    assert await devices.counts(off.json()["access_token"])


async def test_a_step_between_password_and_code_from_before_a_change_lets_nobody_in(devices):
    secret = (await devices.send("POST", "/auth/2fa/setup", devices.laptop, password=PASSWORD)).json()["secret"]
    laptop = (await devices.send(
        "POST", "/auth/2fa/verify-setup", devices.laptop, code=pyotp.TOTP(secret).now(),
    )).json()["access_token"]
    challenge = (await login(devices)).json()["challenge_token"]
    await devices.send("POST", "/auth/change-password", laptop, old_password=PASSWORD, new_password=NEW)
    code = pyotp.TOTP(secret).at(int(time.time()) + 30)
    answer = await devices.send("POST", "/auth/2fa/verify", challenge_token=challenge, code=code)
    assert answer.status_code == 401 and "access_token" not in answer.text


async def test_an_administrator_who_resets_it_ends_the_sign_ins(devices):
    secret = (await devices.send("POST", "/auth/2fa/setup", devices.laptop, password=PASSWORD)).json()["secret"]
    on = await devices.send("POST", "/auth/2fa/verify-setup", devices.laptop, code=pyotp.TOTP(secret).now())
    await devices.by(BOSS, "POST", f"/admin/users/{ANN}/reset-mfa", as_role="Admin")
    assert not await devices.counts(on.json()["access_token"])


# -- the role, and the person --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("role,stays", [("Builder", False), (None, False), ("Viewer", True)])
async def test_another_role_ends_them(devices, role, stays):
    [assignment] = [r for r in devices.pool.rows("auth_gateway.platform_role_assignments") if r["user_id"] == ANN]
    path = f"/admin/platform-roles/{assignment['id']}"
    answer = await (
        devices.by(BOSS, "PATCH", path, as_role="Admin", role=role) if role else devices.by(BOSS, "DELETE", path, as_role="Admin")
    )
    assert answer.is_success and await devices.counts(devices.phone) is stays


async def test_who_was_deleted_is_signed_out_everywhere(devices):
    assert (await devices.by(BOSS, "DELETE", f"/admin/users/{ANN}", as_role="Admin")).status_code == 204
    assert not await devices.counts(devices.phone)
