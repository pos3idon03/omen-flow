"""What a real arq worker logs for a trigger job: the user's words never appear."""

import asyncio
import logging
import time
from typing import Any

import pytest
from arq.jobs import serialize_job
from arq.worker import Retry, Worker, func

from app.features.queue import worker as queue_worker
from app.features.workflow import routing_agent

WORDS = "purple elephant budget"


class FakePipeline:
    def __init__(self, pool: "FakePool") -> None:
        self.pool = pool
        self.commands = 0

    async def __aenter__(self) -> "FakePipeline":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        def queue(*args: Any, **kwargs: Any) -> "FakePipeline":
            self.commands += 1
            return self

        return queue

    async def execute(self) -> list:
        self.pool.executes += 1
        if self.pool.executes == 1:  # run_job's first read: the job, its try number, expire
            return [self.pool.job_bytes, self.pool.job_try, True]
        return [None] * max(self.commands, 1)


class FakePool:
    """Just enough of arq's Redis pool for ``Worker.run_job``."""

    def __init__(self, job_bytes: bytes, job_try: int) -> None:
        self.job_bytes, self.job_try, self.executes = job_bytes, job_try, 0

    def pipeline(self, transaction: bool = True) -> FakePipeline:
        return FakePipeline(self)

    def __getattr__(self, name: str) -> Any:
        async def command(*args: Any, **kwargs: Any) -> None:
            return None

        return command


async def run_through_arq(function, *, job_try: int, args: tuple, name: str = "run_routed_trigger") -> None:
    now_ms = int(time.time() * 1000)
    job = serialize_job(name, args, {"expects_pending": True}, job_try, now_ms)
    pool = FakePool(job, job_try)
    worker = Worker(
        [func(function, name=name)], redis_pool=pool, handle_signals=False,
        max_tries=2, burst=True,
    )
    await worker.run_job("job-1", now_ms)


@pytest.fixture(autouse=True)
def hidden(caplog):
    queue_worker.hide_trigger_arguments()
    yield
    arq_logger = logging.getLogger("arq.worker")
    for f in list(arq_logger.filters):
        arq_logger.removeFilter(f)
    caplog.clear()


ARGS = ("chan-1", "slack", WORDS, {"slack_user_id": "U9"}, {"text": WORDS, "slack_channel": "C1"}, None)


@pytest.mark.parametrize("job_try", [1, 2])
async def test_start_and_success_lines_hide_the_message(caplog, monkeypatch, fake_db, slack_channel, slack_api, job_try):
    async def route(*a, **k):
        return {"status": "routed", "matched": ["wf-1"], "execution": {"response": WORDS}}

    monkeypatch.setattr(routing_agent, "route_incoming_message", route)
    caplog.set_level(logging.DEBUG)
    await run_through_arq(queue_worker.run_routed_trigger, job_try=job_try, args=("chan-sl-1", *ARGS[1:]))
    assert "run_routed_trigger" in caplog.text  # the lines are still there
    assert WORDS not in caplog.text
    assert "words" not in caplog.text


async def test_the_failed_line_hides_the_message_and_the_traceback_text(caplog):
    async def explode(ctx, *args, **kwargs):
        raise ValueError(f"cannot handle {WORDS}")

    caplog.set_level(logging.DEBUG)
    await run_through_arq(explode, job_try=1, args=ARGS)
    assert "failed" in caplog.text and "ValueError" in caplog.text
    assert WORDS not in caplog.text and "elephant" not in caplog.text


async def test_the_start_line_keeps_the_arguments_count_and_try_note(caplog):
    async def fine(ctx, *args, **kwargs):
        return {"status": "ok"}

    caplog.set_level(logging.DEBUG)
    await run_through_arq(fine, job_try=2, args=ARGS)
    start = next(r for r in caplog.records if "→" in str(r.msg))
    assert len(start.args) == 4
    assert "try=2" in start.getMessage()
    assert WORDS not in start.getMessage()


async def test_the_max_retries_line_stays_readable(caplog, capsys):
    async def never(ctx, *args, **kwargs):
        raise AssertionError("must not run")

    caplog.set_level(logging.DEBUG)
    await run_through_arq(never, job_try=3, args=ARGS)
    line = next(r for r in caplog.records if "max retries" in str(r.msg))
    assert line.getMessage().endswith("job-1:run_routed_trigger max retries 2 exceeded")
    assert "Logging error" not in capsys.readouterr().err
    assert WORDS not in caplog.text


async def test_the_retry_line_keeps_its_number(caplog):
    async def retry(ctx, *args, **kwargs):
        raise Retry(defer=2)

    caplog.set_level(logging.DEBUG)
    await run_through_arq(retry, job_try=1, args=ARGS)
    assert "retrying job in 2.00s" in caplog.text


async def test_a_resume_hides_the_answer_and_the_result(caplog):
    async def resume(ctx, *args, **kwargs):
        return {"status": "completed", "response": WORDS}

    caplog.set_level(logging.DEBUG)
    await run_through_arq(resume, job_try=1, args=("run-1", "wf-1", "t-1", WORDS), name="run_user_resume")
    assert "run_user_resume" in caplog.text and WORDS not in caplog.text


async def test_other_jobs_keep_their_log_lines(caplog):
    async def other(ctx, *args, **kwargs):
        return "visible-result"

    now_ms = int(time.time() * 1000)
    job = serialize_job("run_user_workflow", ("run-1", "wf-1", "visible words"), {}, 1, now_ms)
    worker = Worker([func(other, name="run_user_workflow")], redis_pool=FakePool(job, 1), handle_signals=False)
    caplog.set_level(logging.DEBUG)
    await worker.run_job("job-2", now_ms)
    assert "visible words" in caplog.text and "visible-result" in caplog.text
