"""The lines of a run are in the order in which things happened, also when it is stopped while one is written."""

import asyncio
import threading

import pytest

from app.features.observability.activity_manager import log_event


async def test_a_line_is_written_beside_the_loop_and_before_what_comes_after_a_stop(fake_db, monkeypatch):
    begun, go_on, real = threading.Event(), threading.Event(), fake_db.table

    def slow(name):
        if not begun.is_set():
            begun.set()
            go_on.wait(20)
        return real(name)

    monkeypatch.setattr(fake_db, "table", slow)
    run = asyncio.create_task(log_event(thread_id="t", event_type="workflow_started"))
    while not begun.is_set():
        await asyncio.sleep(0.001)  # the loop goes on
    run.cancel()
    asyncio.get_running_loop().call_later(0.05, go_on.set)
    with pytest.raises(asyncio.CancelledError):
        await run
    await log_event(thread_id="t", event_type="workflow_terminated")
    assert [row["event_type"] for row in fake_db.rows("logger_activity")] == ["workflow_started", "workflow_terminated"]
