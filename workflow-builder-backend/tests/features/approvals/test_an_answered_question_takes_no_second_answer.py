"""The first answer of a reviewer stands, also when its step failed afterwards and the answer is still stored there."""

import pytest

from app.dal import approval_dal
from app.features.approvals import approval_resume
from tests.features.approvals.test_scheduled_runs import SEND


@pytest.fixture
async def refused_once(run, rows, answer, fake_db):
    """A no was stored, and then its step failed. A second approval of the same question has the opposite answer."""
    await run.start(SEND)
    run.fail_once = True
    result, row = await answer("rejected")
    assert result["status"] == "error" and run.ran == [] and (await run.state()).interrupts
    twin = {**row, "id": "00000000-0000-0000-0000-0000000000aa", "status": "pending", "metadata": {"target_type": "workflow"}}
    fake_db.seed("approvals", twin)
    return twin["id"]


async def test_the_worker_refuses_the_second_one(run, rows, work, refused_once):
    """Its answer was queued before the first one was stored."""
    await approval_dal.change(refused_once, lambda row: {"status": "approved"})
    before = await run.snapshot()
    await approval_resume.queue_resume(next(row for row in rows() if row["id"] == refused_once))
    assert [result["status"] for result in await work()] == ["out_of_date"]
    assert run.ran == [] and await run.snapshot() == before
