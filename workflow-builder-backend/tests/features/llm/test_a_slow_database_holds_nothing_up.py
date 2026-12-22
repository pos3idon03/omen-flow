"""The line of a model call is written beside the event loop: a database that hangs costs a run a second, not two minutes."""

import asyncio
import threading
import time

import pytest

from app.dal.database import DatabaseManager, db_manager
from app.features.queue import worker
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.utils import model_calls
from app.utils.model_calls import finish_lines
from tests.features.llm.litellm_kit import answers, says

GPT = {"vendor_name": "openai", "name": "gpt-4o", "api_key": "sk-x"}


@pytest.fixture
def stuck(fake_db, monkeypatch):
    """The database answers nothing about ``table`` until ``go`` is set."""
    go, real = threading.Event(), fake_db.table

    def hold(table: str) -> threading.Event:
        def wait(name: str):
            if name == table:
                go.wait(20)
            return real(name)

        monkeypatch.setattr(fake_db, "table", wait)
        return go

    yield hold
    go.set()


async def longest_pause(work) -> tuple[float, float]:
    """How long ``work`` took, and how long the event loop stood still meanwhile."""
    pause, began = 0.0, time.perf_counter()

    async def beat():
        nonlocal pause
        while True:
            last = time.perf_counter()
            await asyncio.sleep(0.01)
            pause = max(pause, time.perf_counter() - last)

    beating = asyncio.create_task(beat())
    await asyncio.sleep(0)
    await work
    beating.cancel()
    return time.perf_counter() - began, pause


@pytest.mark.parametrize("table", ["logger_activity", "llm_vendors"])
async def test_a_database_that_hangs_does_not_stop_the_loop(stuck, fake_db, monkeypatch, table):
    answers(monkeypatch, says("Hi"))
    llm = init_chat_llm_from_db(GPT)
    monkeypatch.setattr(model_calls, "_PATIENCE_SECONDS", 0.3)
    go = stuck(table)
    took, pause = await longest_pause(llm.ainvoke("Hi"))
    assert 0.25 < took < 3 and pause < 0.25
    assert fake_db.rows("logger_activity") == []
    go.set()
    await finish_lines()
    assert len(fake_db.rows("logger_activity")) == 1


async def test_the_worker_waits_for_the_lines_before_it_lets_the_database_go(stuck, fake_db, monkeypatch):
    answers(monkeypatch, says("Hi"))
    monkeypatch.setattr(model_calls, "_PATIENCE_SECONDS", 0.01)
    go = stuck("logger_activity")
    await init_chat_llm_from_db(GPT).ainvoke("Hi")
    asyncio.get_running_loop().call_later(0.2, go.set)
    await worker.shutdown({})
    assert db_manager._client is None and len(fake_db.rows("logger_activity")) == 1


async def test_the_app_waits_for_them_too(fake_db, monkeypatch):
    from app import main

    order = []

    async def noted(name):
        order.append(name)

    monkeypatch.setattr(main, "finish_lines", lambda: noted("lines"))
    monkeypatch.setattr(main.db_manager, "disconnect", lambda: noted("database"))
    monkeypatch.setattr(main.db_manager, "connect", lambda: noted("connect"))
    async with main.lifespan(main.app):
        pass
    assert order == ["connect", "lines", "database"]


async def test_a_shutdown_does_not_wait_for_ever(stuck, monkeypatch):
    answers(monkeypatch, says("Hi"))
    monkeypatch.setattr(model_calls, "_PATIENCE_SECONDS", 0.01)
    monkeypatch.setattr(model_calls, "_LAST_PATIENCE_SECONDS", 0.05)
    go = stuck("logger_activity")
    await init_chat_llm_from_db(GPT).ainvoke("Hi")
    await asyncio.wait_for(finish_lines(), 2)
    go.set()  # else the end of the loop waits for its thread


async def test_the_requests_of_two_threads_never_share_a_connection(monkeypatch):
    """httpcore picks the number of an HTTP/2 stream without a lock, so two threads could take the same one."""
    monkeypatch.setenv("SUPABASE_URL", "https://db.example")
    monkeypatch.setenv("SUPABASE_KEY", "k.k.k")
    manager = DatabaseManager()
    await manager.connect()
    session = manager.client.postgrest.session
    assert session._transport._pool._http2 is False and session.timeout.read == 120
    request = manager.client.table("t").select("*").request
    assert request.headers["apikey"] == "k.k.k" and request.session is session
