"""Two that write about the same answer or the same plan at once: neither takes away what the other has written."""

import asyncio

import pytest

from app.dal import approval_dal
from app.features.approvals import approval_manager, approval_resume
from app.features.workflow import pause_gate
from app.utils.errors import ApprovalOutOfDateError
from tests.features.approvals.conftest import run  # noqa: F401

MARK = "2026-01-01T00:00:00+00:00"


@pytest.fixture
def approval(fake_db):
    fake_db.seed("approvals", {
        "id": "a1", "workflow_id": "wf-1", "thread_id": "t-1", "status": "approved", "interrupt_data": {},
        "metadata": {"note": "n"},
    })
    return fake_db.rows("approvals")[0]


@pytest.fixture
def meanwhile(monkeypatch, approval):
    """``meanwhile(mark)``: another process stores this mark just after the next read."""
    def then(mark: str) -> None:
        real, done = approval_dal.get_approval, []

        async def read(approval_id):
            row = await real(approval_id)
            row = {**row, "metadata": dict(row["metadata"])}
            if not done:
                done.append(1)
                approval["metadata"][mark] = MARK
            return row

        monkeypatch.setattr(approval_dal, "get_approval", read)

    return then


@pytest.mark.parametrize("write,mark", [
    (approval_resume.mark_started, "resume_started_at"), (approval_resume.unmark_started, None),
])
@pytest.mark.parametrize("other", ["resume_queued_at", "resume_given_up_at"])
async def test_the_start_keeps_the_mark_of_another(approval, meanwhile, write, mark, other):
    meanwhile(other)
    await write("a1")
    assert approval["metadata"].keys() == {"note", other} | ({mark} if mark else set())


@pytest.mark.parametrize("write", [approval_resume.give_up, approval_resume.mark_queued])
async def test_a_start_is_never_forgotten(approval, write):
    stale = {**approval, "metadata": dict(approval["metadata"])}
    approval["metadata"]["resume_started_at"] = MARK
    await write(stale)
    assert approval["metadata"] == {"note": "n", "resume_started_at": MARK}


async def test_an_answer_that_was_given_up_stays_so(approval):
    stale = {**approval, "metadata": dict(approval["metadata"])}
    approval["metadata"]["resume_given_up_at"] = MARK
    await approval_resume.mark_queued(stale)
    assert approval["metadata"]["resume_given_up_at"] == MARK


async def test_an_answer_that_begins_just_now_is_not_closed(approval, meanwhile):
    meanwhile("resume_started_at")
    assert await approval_resume.mark_out_of_date("a1", "too late") is None
    assert approval["status"] == "approved" and approval["metadata"]["resume_started_at"] == MARK


async def test_nor_with_its_thread(approval, meanwhile):
    meanwhile("resume_started_at")
    await approval_manager.close_for_thread("t-1", "stopped")
    assert approval["status"] == "approved" and approval["metadata"]["resume_started_at"] == MARK


async def test_one_that_is_only_queued_meanwhile_is_closed(approval, meanwhile):
    meanwhile("resume_queued_at")
    await approval_manager.close_for_thread("t-1", "stopped")
    assert approval["status"] == "superseded" and approval["metadata"]["resume_queued_at"] == MARK


async def test_an_answer_that_has_begun_is_not_asked_again(approval):
    approval["metadata"]["resume_started_at"] = MARK
    await approval_manager._reopen("a1", "approved", {"note": "n"})
    assert approval["status"] == "approved" and approval["metadata"]["resume_started_at"] == MARK


async def test_an_answer_that_is_closed_just_now_does_not_begin(approval, monkeypatch):
    real = approval_dal.get_approval

    async def read(approval_id):
        row = dict(await real(approval_id))
        approval["status"] = "superseded"
        return row

    monkeypatch.setattr(approval_dal, "get_approval", read)
    with pytest.raises(ApprovalOutOfDateError):
        await approval_resume.mark_started("a1")
    assert "resume_started_at" not in approval["metadata"]


async def test_a_stop_of_a_plan_is_not_lost_to_another_writer(run, monkeypatch):  # noqa: F811
    saver, real = run.compiled.checkpointer, type(run.compiled.checkpointer).aget_tuple

    async def slowly(self, config):
        found = await real(self, config)
        await asyncio.sleep(0.01)  # both have read before one of them writes
        return found

    monkeypatch.setattr(type(saver), "aget_tuple", slowly)
    await pause_gate.set_open_step("r1", 2)
    await asyncio.gather(
        pause_gate.set_plan_run("r1", stopped=True), pause_gate.set_open_step("r1", None),
        pause_gate.set_plan_run("r1", paused={"user_id": "u"}),
    )
    assert await pause_gate.plan_run("r1") == {"stopped": True, "open_step": None, "paused": {"user_id": "u"}}
