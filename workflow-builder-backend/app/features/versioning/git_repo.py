"""Low-level git operations for entity versioning.

Manages a local git repository on the shared-files volume where each
prompt/tool is stored as a JSON file. All writes are serialized per
entity via asyncio locks to avoid index conflicts.
"""

import asyncio
import os
import re
import threading
from collections import defaultdict

import git

from app.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_REPO_PATH = os.environ.get(
    "VERSION_HISTORY_PATH",
    "/app/data/shared/version-history",
)

_write_lock = asyncio.Lock()
_SHA = re.compile(r"[0-9a-f]{4,40}")


def _checked(sha: str) -> str:
    """``sha``, which comes from an address. Git would read "--output=x" as an option."""
    if not _SHA.fullmatch(sha):
        raise ValueError("This is no version.")
    return sha


class GitVersionRepo:
    """Thin wrapper around a local git working tree used for versioning."""

    def __init__(self, path: str = _DEFAULT_REPO_PATH) -> None:
        self._path = path
        self._repo: git.Repo | None = None
        self._init_lock = threading.Lock()

    def ensure_repo(self) -> git.Repo:
        """Initialise the repo on first call; return the cached instance."""
        if self._repo is not None:
            return self._repo

        with self._init_lock:
            if self._repo is not None:
                return self._repo

            git_dir = os.path.join(self._path, ".git")
            if os.path.isdir(git_dir):
                self._repo = git.Repo(self._path)
            else:
                os.makedirs(self._path, exist_ok=True)
                self._repo = git.Repo.init(self._path)
                logger.info("Initialised version-history repo at %s", self._path)
            return self._repo

    async def commit_file(
        self,
        rel_path: str,
        content: str,
        message: str,
        author: str = "system",
    ) -> str:
        """Write *content* to *rel_path*, stage, and commit. Returns the SHA."""
        async with _write_lock:
            return await asyncio.to_thread(
                self._commit_file_sync, rel_path, content, message, author,
            )

    def _commit_file_sync(
        self,
        rel_path: str,
        content: str,
        message: str,
        author: str,
    ) -> str:
        repo = self.ensure_repo()
        full_path = os.path.join(self._path, rel_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as fh:
            fh.write(content)
        repo.index.add([rel_path])
        actor = git.Actor(author, f"{author}@omen-flow")
        commit = repo.index.commit(message, author=actor, committer=actor)
        return commit.hexsha

    async def remove_file(
        self,
        rel_path: str,
        message: str,
        author: str = "system",
    ) -> str | None:
        """Remove a tracked file and commit. Returns SHA or None if untracked."""
        async with _write_lock:
            return await asyncio.to_thread(
                self._remove_file_sync, rel_path, message, author,
            )

    def _remove_file_sync(
        self,
        rel_path: str,
        message: str,
        author: str,
    ) -> str | None:
        repo = self.ensure_repo()
        full_path = os.path.join(self._path, rel_path)
        if not os.path.exists(full_path):
            return None
        repo.index.remove([rel_path], working_tree=True)
        actor = git.Actor(author, f"{author}@omen-flow")
        commit = repo.index.commit(message, author=actor, committer=actor)
        return commit.hexsha

    async def log(self, rel_path: str, max_count: int = 50) -> list[dict]:
        """Return commit history for a specific file, newest first."""
        return await asyncio.to_thread(self._log_sync, rel_path, max_count)

    def _log_sync(self, rel_path: str, max_count: int) -> list[dict]:
        repo = self.ensure_repo()
        full_path = os.path.join(self._path, rel_path)
        if not os.path.exists(full_path):
            try:
                repo.git.log("--oneline", "-1", "--", rel_path)
            except git.GitCommandError:
                return []

        try:
            commits = list(
                repo.iter_commits(paths=rel_path, max_count=max_count),
            )
        except git.GitCommandError:
            return []

        return [
            {
                "sha": c.hexsha,
                "short_sha": c.hexsha[:8],
                "message": c.message.strip(),
                "author": c.author.name,
                "timestamp": c.committed_datetime.isoformat(),
            }
            for c in commits
        ]

    async def show(self, sha: str, rel_path: str) -> str:
        """Return file content at a specific commit."""
        return await asyncio.to_thread(self._show_sync, sha, rel_path)

    def _show_sync(self, sha: str, rel_path: str) -> str:
        repo = self.ensure_repo()
        return repo.git.show(f"{_checked(sha)}:{rel_path}")

    async def show_current(self, rel_path: str) -> str | None:
        """The newest content of a file, or None when it has no version or was deleted."""
        return await asyncio.to_thread(self._show_current_sync, rel_path)

    def _show_current_sync(self, rel_path: str) -> str | None:
        repo = self.ensure_repo()
        try:
            return repo.git.show(f"HEAD:{rel_path}")
        except git.GitCommandError:
            return None

    async def diff(self, sha_old: str, sha_new: str, rel_path: str) -> str:
        """Unified diff between two commits for a file."""
        return await asyncio.to_thread(
            self._diff_sync, sha_old, sha_new, rel_path,
        )

    def _diff_sync(self, sha_old: str, sha_new: str, rel_path: str) -> str:
        repo = self.ensure_repo()
        return repo.git.diff(_checked(sha_old), _checked(sha_new), "--", rel_path)


version_repo = GitVersionRepo()
