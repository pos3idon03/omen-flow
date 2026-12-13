"""Periodic cleanup of stale files on the shared-files Docker volume.

The shared volume is used for temporary file exchange between the backend,
MCP servers, and helper containers.  What has a link is in the storage too,
but it stays here for the next step or message, until this sweeper takes it.

A run that waits for a reviewer needs its files when it goes on, maybe days
later. Nothing says which run made a file, so while any run waits all of them
are kept for longer.
"""

import asyncio
import os
import time
from datetime import UTC, datetime

from app.dal import approval_dal
from app.utils.config import get_shared_files_dir, get_env_int
from app.utils.logger import get_logger

logger = get_logger(__name__)

CLEANUP_INTERVAL_SECONDS = get_env_int("SHARED_FILES_CLEANUP_INTERVAL", 1800)
SHARED_FILE_TTL_SECONDS = get_env_int("SHARED_FILES_TTL", 24 * 3600)  # people do not answer a plan within the hour
WAITING_FILE_TTL_SECONDS = 7 * 24 * 3600  # as long as the documents-reader keeps the files that were sent

PROTECTED_DIRS: set[str] = {"version-history"}


def cleanup_stale_files(
    *,
    ttl_seconds: int | None = None,
    shared_dir: str | None = None,
) -> int:
    """Delete files older than *ttl_seconds* from the shared volume.

    Skips directories listed in ``PROTECTED_DIRS`` (e.g. the git
    version-history tree).  Empty directories left behind after file
    removal are pruned as well.

    Returns the number of files deleted.
    """
    ttl = ttl_seconds if ttl_seconds is not None else SHARED_FILE_TTL_SECONDS
    root = shared_dir or get_shared_files_dir()

    if not os.path.isdir(root):
        return 0

    now = time.time()
    cutoff = now - ttl
    deleted = 0

    for dirpath, dirnames, filenames in os.walk(root, topdown=True):
        dirnames[:] = [
            d for d in dirnames if d not in PROTECTED_DIRS
        ]

        for fname in filenames:
            filepath = os.path.join(dirpath, fname)
            try:
                if os.stat(filepath).st_mtime < cutoff:
                    os.unlink(filepath)
                    deleted += 1
                    logger.debug("Deleted a stale shared file")
            except OSError as exc:
                logger.warning("Could not delete a stale shared file: %s", type(exc).__name__)

    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        rel = os.path.relpath(dirpath, root)
        if rel == "." or rel.split(os.sep)[0] in PROTECTED_DIRS:
            continue
        try:
            if not os.listdir(dirpath):
                os.rmdir(dirpath)
                logger.debug("Removed empty directory: %s", dirpath)
        except OSError:
            pass

    return deleted


async def _seconds_to_keep() -> int:
    """Longer while a run waits for a reviewer, has just been answered and goes on, or when nobody can tell."""
    try:
        since = datetime.fromtimestamp(time.time() - SHARED_FILE_TTL_SECONDS, UTC).isoformat()
        needed = await approval_dal.list_all_pending_thread_ids() or await approval_dal.list_resolved(since, 1)
    except Exception as exc:
        logger.warning("Shared-files cleanup: unknown whether a run waits, so files stay: %s", type(exc).__name__)
        needed = True
    return max(SHARED_FILE_TTL_SECONDS, WAITING_FILE_TTL_SECONDS) if needed else SHARED_FILE_TTL_SECONDS


async def shared_files_cleanup_loop() -> None:
    """Run ``cleanup_stale_files`` periodically until cancelled."""
    while True:
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
        try:
            count = cleanup_stale_files(ttl_seconds=await _seconds_to_keep())
            if count:
                logger.info(
                    "Shared-files cleanup: deleted %d stale file(s)", count,
                )
        except Exception as exc:
            logger.error("Shared-files cleanup cycle failed: %s", type(exc).__name__)
