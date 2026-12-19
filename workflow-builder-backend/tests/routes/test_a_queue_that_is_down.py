"""A run that could not be queued is refused with a sentence for people; the log has the type of the error only."""

import pytest

from tests.features.approvals.conftest import run  # noqa: F401
from tests.features.approvals.test_a_stopped_run_never_acts import for_the_sender
from tests.features.approvals.test_scheduled_runs import SEND
from tests.features.approvals.test_stop_and_shutdown import job

START = ("/runs/start", {"message": "go", "thread_id": "t-9"})
RESUME = ("/runs/resume", {"input": "no", "thread_id": "t-1"})


@pytest.mark.parametrize("path,body", [START, RESUME])
async def test_it_is_not_described(run, client, fake_redis, monkeypatch, caplog, path, body):  # noqa: F811
    for_the_sender(monkeypatch)
    run.plan = [SEND]
    await job()

    async def fail(*args, **kwargs):
        raise ConnectionError("purple elephant")

    monkeypatch.setattr(fake_redis.arq_pool, "enqueue_job", fail)
    response = await client.post(path, json={"workflow_id": "wf-1", **body})
    assert response.status_code == 503
    assert response.json() == {
        "detail": "This cannot be started right now. Please try again in a moment.", "refused": True,
    }
    assert "Run not queued: " in caplog.text and "purple elephant" not in caplog.text
