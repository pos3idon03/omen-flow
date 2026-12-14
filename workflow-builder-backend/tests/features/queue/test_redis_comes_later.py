"""After a reboot Docker starts everything at once, so Redis may answer only after the backend has started."""

import asyncio
from types import SimpleNamespace

import pytest

from app import main
from app.features.queue import redis_pool
from app.features.scheduler import scheduler_loop
from app.features.shared_files import cleanup
from tests.fakes import FakeArqPool


class Server:
    """A Redis that refuses until ``up``. ``open`` counts the clients that were not closed."""

    def __init__(self) -> None:
        self.up, self.pool_up, self.asked, self.open = False, True, 0, 0
        self.pool = FakeArqPool()
        self.pool.aclose = self._nothing

    async def _nothing(self) -> None:
        return None

    def client(self, **options):
        self.open += 1
        return SimpleNamespace(ping=self._ping, aclose=self._close)

    async def _ping(self) -> bool:
        self.asked += 1
        if not self.up:
            raise ConnectionError("purple elephant")
        return True

    async def _close(self) -> None:
        self.open -= 1

    async def create_pool(self, settings):
        if not self.pool_up:
            raise ConnectionError("purple elephant")
        return self.pool


@pytest.fixture
def server(monkeypatch):
    server, manager = Server(), redis_pool.RedisManager()
    monkeypatch.setattr(redis_pool, "Redis", server.client)
    monkeypatch.setattr(redis_pool, "create_pool", server.create_pool)
    monkeypatch.setattr(redis_pool, "RETRY_SECONDS", 0.01)

    async def nothing(*args):
        return None

    async def forever():
        await asyncio.Event().wait()

    for where, names in {
        main: ("boot_governance", "shutdown_governance", "seed_builtin_tools", "seed_general_agent", "run_dev_seed"),
        main.db_manager: ("connect", "disconnect"),
    }.items():
        for name in names:
            monkeypatch.setattr(where, name, nothing)
    monkeypatch.setattr(main, "init_tracing", lambda: None)
    monkeypatch.setattr(main, "redis_manager", manager)
    monkeypatch.setattr(scheduler_loop, "start", lambda: [])
    monkeypatch.setattr(cleanup, "shared_files_cleanup_loop", forever)
    server.manager = manager
    return server


async def until(happened) -> None:
    async with asyncio.timeout(2):
        while not happened():
            await asyncio.sleep(0.01)


def works(manager) -> bool:
    try:
        return bool(manager.redis and manager.arq_pool)
    except RuntimeError:
        return False


@pytest.mark.parametrize("late", ["up", "pool_up"])
async def test_the_queue_turns_on_when_redis_answers(server, late):
    server.up, server.pool_up = late != "up", late != "pool_up"
    async with main.lifespan(main.app):
        await until(lambda: server.asked >= 3)
        assert not works(server.manager)
        server.up = server.pool_up = True
        await until(lambda: works(server.manager))
        await server.manager.arq_pool.enqueue_job("run_x")
        asked = server.asked
        await asyncio.sleep(0.05)
        assert server.asked == asked and server.open == 1, "it goes on connecting, or left a client open"
    assert server.open == 0


async def test_the_backend_stops_while_redis_is_still_away(server):
    async with main.lifespan(main.app):
        await until(lambda: server.asked >= 2)
    asked = server.asked
    await asyncio.sleep(0.05)
    assert server.asked == asked and server.open == 0


async def test_nothing_waits_when_redis_is_there(server):
    server.up = True
    async with main.lifespan(main.app):
        assert works(server.manager) and server.asked == 1


async def test_a_redis_that_stays_away_is_reported_now_and_then(server, monkeypatch, caplog):
    assert redis_pool.WARN_SECONDS == 300
    monkeypatch.setattr(redis_pool, "WARN_SECONDS", 0.1)
    monkeypatch.setenv("REDIS_URL", "redis://:green-mango@redis:6379/0")
    trying = asyncio.create_task(server.manager.keep_connecting())
    warnings = []

    def warned() -> bool:
        warnings[:] = [r for r in caplog.records if r.name == redis_pool.logger.name and r.levelname == "WARNING"]
        return len(warnings) >= 2

    await until(warned)
    assert server.asked >= 2 * len(warnings), "it warns about every try"
    trying.cancel()
    text = " ".join(r.getMessage() for r in warnings)
    assert "ConnectionError" in text
    assert not any(word in text for word in ("green-mango", "purple elephant", "redis://"))
