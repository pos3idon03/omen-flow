"""High-level versioning operations for prompts, tool instructions, agents and skills.

Every public function is async and safe to call from route handlers.
Git failures are logged but never propagate — the database operation
always takes precedence.
"""

from datetime import datetime, timezone
from typing import Any

from app.dal import agent_dal, prompt_dal, skill_dal, tool_dal
from app.features.agents.config_checks import check_agent_config
from app.features.skills import package
from app.features.versioning.git_repo import version_repo
from app.features.versioning.secrets import with_secrets_of
from app.features.versioning.serializers import (
    changed_parts,
    deserialize_snapshot,
    readable_diff,
    serialize_agent,
    serialize_prompt,
    serialize_skill,
    serialize_tool,
    tool_texts,
)
from app.utils.errors import SkillNotFoundError, WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)

ENTITY_PROMPT = "prompt"
ENTITY_TOOL = "tool"
ENTITY_AGENT = "agent"
ENTITY_SKILL = "skill"

_SERIALIZE = {ENTITY_AGENT: serialize_agent, ENTITY_SKILL: serialize_skill}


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


async def record(
    entity_type: str,
    after: dict[str, Any],
    author: str | None,
    before: dict[str, Any] | None = None,
    summary: str = "",
) -> None:
    """Keep an agent or a skill as it is after a change.

    When ``before`` is not the newest version, it is kept first: what was made before there was a history, or
    whose version could not be written, can still be brought back.
    """
    entity_id = str(after["id"])
    path = _rel_path(entity_type, entity_id)
    try:
        new = _SERIALIZE[entity_type](after)
        parts: list[str] = []
        if before is not None:
            old = deserialize_snapshot(_SERIALIZE[entity_type](before))
            newest = await version_repo.show_current(path)
            if newest is None or deserialize_snapshot(newest) != old:
                await version_repo.commit_file(
                    path, _SERIALIZE[entity_type](before), f"Before the next change: {before['name']}",
                )
            parts = changed_parts(old, deserialize_snapshot(new))
            if not parts:
                return
        about = [text for text in (summary, f"Changed: {', '.join(parts)}" if parts else "") if text]
        title = f"{'Update' if before else 'Create'} {entity_type}: {after['name']}"
        await version_repo.commit_file(path, new, "\n\n".join([title, *about]), author=author or "system")
    except Exception:
        logger.exception("Failed to version %s %s", entity_type, entity_id)


async def current_version_of_agent(row: dict[str, Any]) -> str:
    """The name of the version that an agent has now, which is kept first when it is not yet."""
    await record(ENTITY_AGENT, row, None, row)
    path = _rel_path(ENTITY_AGENT, str(row["id"]))
    newest = await version_repo.show_current(path)
    if newest is None or deserialize_snapshot(newest) != deserialize_snapshot(serialize_agent(row)):
        raise WorkflowBuilderError("This version of the agent could not be kept. Please try again.", status_code=503)
    return (await version_repo.log(path, 1))[0]["sha"]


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
    """Return a unified diff between *sha* and the newest version."""
    old = await get_version(entity_type, entity_id, sha)
    newest = await version_repo.show_current(_rel_path(entity_type, entity_id))
    return readable_diff(old, deserialize_snapshot(newest) if newest else {})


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
    elif entity_type == ENTITY_AGENT:
        await _restore_agent(entity_id, snapshot, user_id, summary or f"Revert to {sha[:8]}")
    elif entity_type == ENTITY_SKILL:
        await _restore_skill(entity_id, snapshot, user_id, summary or f"Revert to {sha[:8]}")
    else:
        raise ValueError(f"Unknown entity type: {entity_type}")

    return snapshot


async def _restore_agent(agent_id: str, snapshot: dict[str, Any], author: str | None, summary: str) -> None:
    """The rules may have changed since that version, so it is checked like any other change."""
    now = await agent_dal.get_agent(agent_id)
    if now:
        config = with_secrets_of(now.get("config") or {}, snapshot["config"])
        await check_agent_config(config)
        row = await agent_dal.update_agent(
            agent_id, {"name": snapshot["name"], "description": snapshot["description"], "config": config},
        )
    if not now or not row:
        raise WorkflowBuilderError("Agent not found", status_code=404)
    await record(ENTITY_AGENT, row, author, now, summary)


async def _restore_skill(skill_id: str, snapshot: dict[str, Any], author: str | None, summary: str) -> None:
    now = await skill_dal.get_skill(skill_id)
    skill = package.from_parts(**snapshot)
    row = now and await skill_dal.update_skill(
        skill_id, {**package.columns(skill), "updated_at": datetime.now(timezone.utc).isoformat()},
    )
    if not now or not row:
        raise SkillNotFoundError(skill_id)
    await record(ENTITY_SKILL, row, author, now, summary)
