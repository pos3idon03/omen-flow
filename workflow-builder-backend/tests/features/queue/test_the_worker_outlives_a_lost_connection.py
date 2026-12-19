"""A connection to Redis that breaks ends nothing: the worker goes on, and runs each job once. This is arq's own loop."""

import asyncio
from pathlib import Path

import pytest
import yaml
from arq import func
from arq.connections import create_pool
from arq.constants import in_progress_key_prefix
from arq.worker import Worker
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from app.features.queue import redis_pool, worker
from tests.fakes import FakeRedis
from tests.small_redis import SmallRedis


@pytest.fixture
async def small_redis(monkeypatch):
    async def nothing(*args) -> None: ...

    monkeypatch.setattr("app.features.workflow.pause_gate.check_library", nothing)
    monkeypatch.setattr("app.features.tracing.tracing_integration.init_tracing", lambda: None)
    for manager in ("app.dal.database.db_manager", "app.features.queue.redis_pool.redis_manager"):
        monkeypatch.setattr(f"{manager}.connect", nothing)
    monkeypatch.setattr(redis_pool.redis_manager, "_redis", FakeRedis())  # for the threads. The jobs are on the small one
    server = SmallRedis()
    await server.start()
    monkeypatch.setenv("REDIS_URL", f"redis://127.0.0.1:{server.port}/0")
    monkeypatch.delenv("REDIS_PASSWORD", raising=False)
    yield server
    await server.stop()


async def work(server: SmallRedis, *, retry: Retry | None = None, ready=None) -> list[str]:
    """The jobs that ran until the queue was empty."""
    ran: list[str] = []
    settings = worker._redis_settings()
    settings.retry = retry or settings.retry
    api = await create_pool(redis_pool.redis_settings())

    async def job(ctx, name: str) -> str:
        ran.append(name)
        return name

    async def on_startup(ctx) -> None:
        await worker.startup(ctx)
        if ready:
            await ready(ctx)

    for name in ("one", "two"):
        await api.enqueue_job("job", name, _job_id=name)
    await api.aclose()
    server.sent.clear()
    loop = Worker(
        [func(job, name="job", max_tries=5)], redis_settings=settings, on_startup=on_startup, burst=True, poll_delay=0.001,
        handle_signals=False,
    )
    async with asyncio.timeout(10):
        await loop.async_run()
    await loop.pool.aclose()
    return sorted(ran)


async def test_each_command_may_fail_before_or_after_redis_did_it(small_redis):
    assert await work(small_redis) == ["one", "two"]
    commands = len(small_redis.sent)
    assert commands > 30
    for at in range(1, commands + 1):
        for done in (False, True):
            small_redis.values.clear()
            small_redis.drop_at, small_redis.done = None, False

            async def cut(ctx) -> None:
                small_redis.sent.clear()
                small_redis.drop_at, small_redis.done = at, done

            assert await work(small_redis, retry=Retry(NoBackoff(), 20), ready=cut) == ["one", "two"], (at, done)
            left = [key for key in small_redis.values if key.startswith(in_progress_key_prefix.encode())]
            assert not left and not small_redis.queue, (at, done)


async def test_the_worker_waits_for_a_redis_that_restarts(small_redis):
    async def restarts(ctx) -> None:
        await small_redis.stop()
        asyncio.get_running_loop().call_later(0.3, lambda: asyncio.ensure_future(small_redis.start()))

    assert await work(small_redis, ready=restarts) == ["one", "two"]


async def test_a_job_that_a_killed_worker_had_is_tried_again_at_once(small_redis):
    small_redis.values[f"{in_progress_key_prefix}one".encode()] = b"1"
    small_redis.values[b"arq:retry:one"] = b"1"
    assert await work(small_redis) == ["one", "two"]


def test_a_new_job_is_seen_soon_and_docker_gives_the_worker_time_to_end():
    """By itself Docker kills it after 10 s."""
    assert worker.WorkerSettings.poll_delay <= 0.1
    compose = Path(__file__).resolve().parents[4] / "docker-compose.yml"
    if compose.exists():
        assert yaml.safe_load(compose.read_text())["services"]["workflow-worker"]["stop_grace_period"] == "60s"


def test_only_the_loop_of_the_worker_sends_again_what_got_no_answer():
    """The API would not know whether a run that it starts is queued: it asks, and tells so."""
    assert redis_pool.redis_settings().retry is None and redis_pool.redis_settings().retry_on_error is None
