"""Files in the shared folder go after their time. The history of the prompts, which is kept there too, stays."""

import asyncio
import os
import time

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


async def test_a_fault_does_not_end_the_clean_up(monkeypatch):
    calls = []

    def broken():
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
