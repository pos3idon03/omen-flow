"""Only a token that the gateway gave for a finished sign-in lets somebody in."""

import time

import jwt
import pytest

KEY = "s" * 32
PERSON = "00000000-0000-0000-0000-00000000000a"


@pytest.fixture
def ask(client, monkeypatch, fake_db):
    """The status of a list of one's own things, for a token with these claims."""
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    monkeypatch.setenv("JWT_SECRET", KEY)

    async def go(key: str | None = KEY, algorithm: str = "HS256", **claims) -> int:
        content = {"sub": PERSON, "platform_role": "Viewer", "auth_time": time.time(), "exp": int(time.time()) + 60}
        content = {name: value for name, value in {**content, **claims}.items() if value != "missing"}
        token = jwt.encode(content, key, algorithm)
        return (await client.get("/chat/conversations", headers={"Authorization": f"Bearer {token}"})).status_code

    return go


async def test_a_finished_sign_in(ask):
    assert await ask() == 200


async def test_the_password_alone_is_not_enough_with_a_second_factor(ask):
    """The gateway signs the token for the step between password and code with the same secret."""
    assert await ask(purpose="2fa_challenge") == 401
    assert await ask(purpose="2fa_challenge", platform_role=None) == 401


async def test_no_other_purpose_signs_in_either(ask):
    assert await ask(purpose="something new") == 401


@pytest.mark.parametrize("seconds,status", [(5, 200), (0, 401), (-1, 401)])
async def test_until_it_expires(ask, seconds, status):
    assert await ask(exp=int(time.time()) + seconds) == status


async def test_one_that_lasts_for_days_is_refused(ask):
    """As the gateway made them before a sign-in could end: their role could be long gone."""
    assert await ask(auth_time="missing", exp=int(time.time()) + 6 * 24 * 3600) == 401
    assert await ask(exp="missing") == 401


async def test_the_signature_is_checked(ask):
    assert await ask(key="t" * 32) == 401
    assert await ask(key=None, algorithm="none") == 401
    assert await ask(key="s" * 64, algorithm="HS512") == 401
