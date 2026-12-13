"""The API and the worker both reach a Redis that asks for a password."""

from urllib.parse import quote

import pytest

from app.features.queue import redis_pool, worker

ODD_PASSWORD = "p@ss:w/rd#1?%41 +&é'\"$x"


@pytest.fixture(params=["api client", "api queue", "worker"])
async def connect_settings(request, monkeypatch: pytest.MonkeyPatch):
    """Returns the connection values one of the three readers ends up with."""

    async def read() -> dict:
        if request.param == "worker":
            return vars(worker._redis_settings())

        seen: dict[str, dict] = {}

        class FakeRedis:
            def __init__(self, **kwargs) -> None:
                seen["api client"] = {**kwargs, "database": kwargs["db"]}

            async def ping(self) -> None: ...

        async def fake_pool(settings):
            seen["api queue"] = vars(settings)

        monkeypatch.setattr(redis_pool, "Redis", FakeRedis)
        monkeypatch.setattr(redis_pool, "create_pool", fake_pool)
        await redis_pool.RedisManager().connect()
        return seen[request.param]

    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("REDIS_PASSWORD", raising=False)
    return read


async def test_password_comes_from_its_own_variable(connect_settings, monkeypatch):
    monkeypatch.setenv("REDIS_PASSWORD", ODD_PASSWORD)

    settings = await connect_settings()

    assert settings["password"] == ODD_PASSWORD
    assert (settings["host"], settings["port"], settings["database"]) == ("redis", 6379, 0)
    assert settings["ssl"] is False


async def test_password_in_the_url_is_decoded(connect_settings, monkeypatch):
    monkeypatch.setenv("REDIS_URL", f"rediss://:{quote(ODD_PASSWORD, safe='')}@cache.example:6380/2")

    settings = await connect_settings()

    assert settings["password"] == ODD_PASSWORD
    assert (settings["host"], settings["port"], settings["database"]) == ("cache.example", 6380, 2)
    assert settings["ssl"] is True


@pytest.mark.parametrize("variable", [None, "", "from-variable"])
@pytest.mark.parametrize(
    ("login", "user", "password"),
    [
        # Nothing about a password in the URL: REDIS_PASSWORD decides.
        ("", None, "VARIABLE"),
        ("@", None, "VARIABLE"),
        ("app@", "app", "VARIABLE"),
        # A password in the URL wins.
        (":from-url@", None, "from-url"),
        ("app:from-url@", "app", "from-url"),
        ("a%40b:from%2Furl@", "a@b", "from/url"),
        # An empty one says that this Redis has no password.
        (":@", None, None),
        ("app:@", "app", None),
    ],
)
async def test_who_decides_the_login(connect_settings, monkeypatch, login, user, password, variable):
    monkeypatch.setenv("REDIS_URL", f"redis://{login}cache.example:6379/0")
    if variable is not None:
        monkeypatch.setenv("REDIS_PASSWORD", variable)

    settings = await connect_settings()

    assert settings["username"] == user
    assert settings["password"] == ((variable or None) if password == "VARIABLE" else password)


async def test_the_password_is_not_logged(connect_settings, monkeypatch, caplog):
    caplog.set_level("DEBUG")
    monkeypatch.setenv("REDIS_PASSWORD", "made-up-password")

    await connect_settings()

    assert "made-up-password" not in caplog.text
