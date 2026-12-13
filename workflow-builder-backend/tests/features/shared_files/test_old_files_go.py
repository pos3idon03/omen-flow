"""Files in the shared folder go after their time. The history of the prompts, which is kept there too, stays."""

import asyncio
import os
import time
from datetime import UTC, datetime

import pytest

from app.features.shared_files import cleanup


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """``put(name, age)`` writes a file that is so many seconds old, at a time that stands still."""
    now = time.time()
    monkeypatch.setattr(cleanup.time, "time", lambda: now)

    def put(name: str, age: float):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        os.utime(path, (now - age, now - age))
        return path

    put.root = str(tmp_path)
    return put


@pytest.mark.parametrize("age,stays", [(0, True), (99, True), (100, True), (101, False), (10**8, False), (-50, True)])
def test_exactly_after_its_time(folder, age, stays):
    file = folder("a.pdf", age)
    assert cleanup.cleanup_stale_files(ttl_seconds=100, shared_dir=folder.root) == (not stays)
    assert file.exists() is stays


def test_the_history_stays_and_empty_folders_go(folder):
    kept, old, new = folder("version-history/prompts/a.json", 999), folder("run-1/deep/a.pdf", 999), folder("run-2/b.pdf", 1)
    assert cleanup.cleanup_stale_files(ttl_seconds=100, shared_dir=folder.root) == 1
    assert kept.exists() and new.exists() and not old.parent.parent.exists()


def test_one_that_cannot_be_deleted_holds_up_no_other(folder, monkeypatch):
    first, second = folder("a.pdf", 999), folder("b.pdf", 999)
    unlink = os.unlink

    def refuse(path):
        if str(path) == str(first):
            raise PermissionError(path)
        unlink(path)

    monkeypatch.setattr(cleanup.os, "unlink", refuse)
    assert cleanup.cleanup_stale_files(ttl_seconds=100, shared_dir=folder.root) == 1 and not second.exists()


def test_without_a_folder_there_is_nothing_to_do(tmp_path):
    assert cleanup.cleanup_stale_files(ttl_seconds=1, shared_dir=str(tmp_path / "gone")) == 0


HOUR, DAY = 3600, 86400


@pytest.fixture
def sweep(folder, fake_db, monkeypatch):
    """One round of the clean-up, as the app runs it."""
    monkeypatch.setattr(cleanup, "get_shared_files_dir", lambda: folder.root)

    async def once():
        rounds = iter([None])

        async def sleep(_):
            if next(rounds, "over") == "over":
                raise asyncio.CancelledError

        monkeypatch.setattr(cleanup.asyncio, "sleep", sleep)
        with pytest.raises(asyncio.CancelledError):
            await cleanup.shared_files_cleanup_loop()

    return once


def approval(fake_db, status: str, answered_before: float | None = None) -> None:
    at = None if answered_before is None else datetime.fromtimestamp(time.time() - answered_before, UTC).isoformat()
    fake_db.table("approvals").insert({"thread_id": "t-1", "status": status, "resolved_at": at}).execute()


async def test_without_a_run_that_waits_they_go_after_an_hour(folder, sweep, fake_db):
    approval(fake_db, "approved", answered_before=2 * HOUR)
    new, old = folder("new.pdf", HOUR - 60), folder("old.pdf", HOUR + 60)
    await sweep()
    assert new.exists() and not old.exists()


async def test_while_a_run_waits_for_a_reviewer_they_stay_for_a_week(folder, sweep, fake_db):
    approval(fake_db, "pending")
    days, weeks = folder("days.pdf", 6 * DAY), folder("weeks.pdf", 8 * DAY)
    await sweep()
    assert days.exists() and not weeks.exists()


@pytest.mark.parametrize("status", ["approved", "rejected"])
async def test_the_run_that_was_just_answered_still_finds_them(folder, sweep, fake_db, status):
    approval(fake_db, status, answered_before=60)
    file = folder("report.pdf", DAY)
    await sweep()
    assert file.exists()


async def test_while_nobody_can_tell_whether_a_run_waits_they_stay(folder, sweep, monkeypatch, caplog):
    async def down():
        raise ConnectionError("postgresql://secret")

    monkeypatch.setattr(cleanup.approval_dal, "list_all_pending_thread_ids", down)
    file = folder("report.pdf", DAY)
    await sweep()
    assert file.exists() and "secret" not in caplog.text


async def test_a_fault_does_not_end_the_clean_up(fake_db, monkeypatch):
    calls = []

    def broken(**_):
        calls.append(1)
        if len(calls) == 3:
            raise asyncio.CancelledError
        raise OSError("disk")

    async def at_once(_):
        return None

    monkeypatch.setattr(cleanup, "cleanup_stale_files", broken)
    monkeypatch.setattr(cleanup.asyncio, "sleep", at_once)
    with pytest.raises(asyncio.CancelledError):
        await cleanup.shared_files_cleanup_loop()
    assert len(calls) == 3
