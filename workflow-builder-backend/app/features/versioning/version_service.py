"""High-level versioning operations for prompts and tool instructions.

Every public function is async and safe to call from route handlers.
Git failures are logged but never propagate — the database operation
always takes precedence.
"""

from typing import Any

from app.dal import prompt_dal, tool_dal
from app.features.versioning.git_repo import version_repo
from app.features.versioning.serializers import (
    deserialize_snapshot,
    serialize_prompt,
    serialize_tool,
    tool_texts,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

ENTITY_PROMPT = "prompt"
ENTITY_TOOL = "tool"


def _rel_path(entity_type: str, entity_id: str) -> str:
    return f"{entity_type}s/{entity_id}.json"


async def snapshot_prompt(
    prompt_id: str,
    row: dict[str, Any],
    user_id: str | None = None,
    summary: str = "",
) -> str | None:
    """Commit the current prompt state. Returns the SHA or None on error."""
    try:
        content = serialize_prompt(row)
        name = row.get("name", prompt_id)
        message = f"Update prompt: {name}"
        if summary:
            message += f"\n\n{summary}"
        sha = await version_repo.commit_file(
            _rel_path(ENTITY_PROMPT, prompt_id),
            content,
            message,
            author=user_id or "system",
        )
        logger.debug("Versioned prompt %s -> %s", prompt_id, sha[:8])
        return sha
    except Exception:
        logger.exception("Failed to version prompt %s", prompt_id)
        return None


async def snapshot_tool(
    tool_id: str,
    row: dict[str, Any],
    user_id: str | None = None,
    summary: str = "",
) -> str | None:
    """Commit the current tool state. Returns the SHA or None on error."""
    try:
        content = serialize_tool(row)
        name = row.get("name", tool_id)
        message = f"Update tool instructions: {name}"
        if summary:
            message += f"\n\n{summary}"
        sha = await version_repo.commit_file(
            _rel_path(ENTITY_TOOL, tool_id),
            content,
            message,
            author=user_id or "system",
        )
        logger.debug("Versioned tool %s -> %s", tool_id, sha[:8])
        return sha
    except Exception:
        logger.exception("Failed to version tool %s", tool_id)
        return None


async def delete_entity_history(
    entity_type: str,
    entity_id: str,
    user_id: str | None = None,
) -> None:
    """Remove the versioned file for a deleted entity."""
    try:
        await version_repo.remove_file(
            _rel_path(entity_type, entity_id),
            f"Delete {entity_type}: {entity_id}",
            author=user_id or "system",
        )
    except Exception:
        logger.exception(
            "Failed to remove version history for %s %s",
            entity_type,
            entity_id,
        )


async def get_history(
    entity_type: str,
    entity_id: str,
    limit: int = 50,
) -> list[dict]:
    """Return commit log entries for an entity, newest first."""
    return await version_repo.log(_rel_path(entity_type, entity_id), limit)


async def get_version(
    entity_type: str,
    entity_id: str,
    sha: str,
) -> dict[str, Any]:
    """Return the full parsed snapshot at *sha*."""
    raw = await version_repo.show(sha, _rel_path(entity_type, entity_id))
    return deserialize_snapshot(raw)


async def get_diff(
    entity_type: str,
    entity_id: str,
    sha: str,
) -> str:
    """Return a unified diff between *sha* and the current HEAD."""
    return await version_repo.diff_to_current(
        sha, _rel_path(entity_type, entity_id),
    )


async def compare_versions(
    entity_type: str,
    entity_id: str,
    sha_old: str,
    sha_new: str,
) -> str:
    """Return a unified diff between two arbitrary commits."""
    return await version_repo.diff(
        sha_old, sha_new, _rel_path(entity_type, entity_id),
    )


async def revert(
    entity_type: str,
    entity_id: str,
    sha: str,
    user_id: str | None = None,
    summary: str = "",
) -> dict[str, Any]:
    """Restore the DB row to the state at *sha* and commit a new version.

    Returns the restored snapshot dict.
    """
    snapshot = await get_version(entity_type, entity_id, sha)

    if entity_type == ENTITY_PROMPT:
        await prompt_dal.update_prompt(entity_id, snapshot)
        revert_msg = summary or f"Revert to {sha[:8]}"
        await snapshot_prompt(entity_id, snapshot, user_id, revert_msg)
    elif entity_type == ENTITY_TOOL:
        snapshot = tool_texts(snapshot)
        await tool_dal.update_tool(entity_id, snapshot)
        revert_msg = summary or f"Revert to {sha[:8]}"
        await snapshot_tool(entity_id, snapshot, user_id, revert_msg)
    else:
        raise ValueError(f"Unknown entity type: {entity_type}")

    return snapshot
