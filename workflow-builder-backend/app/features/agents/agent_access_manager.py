"""Business logic for per-user agent access control."""

from typing import Any

from app.dal import agent_access_dal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def list_all_access() -> list[dict[str, Any]]:
    """Return every agent-access grant (admin listing)."""
    return await agent_access_dal.list_all()


async def list_access_for_user(user_id: str) -> list[dict[str, Any]]:
    """Return all agent-access grants for a given user."""
    return await agent_access_dal.list_access_for_user(user_id)


async def list_user_accessible_agent_ids(user_id: str) -> list[str]:
    """Return the set of agent IDs a user may invoke."""
    rows = await agent_access_dal.list_access_for_user(user_id)
    return [str(r["agent_id"]) for r in rows]


async def sync_user_access(
    user_id: str,
    agents: list[dict[str, str]],
    username: str = "",
    email: str = "",
) -> list[dict[str, Any]]:
    """Bulk-replace agent grants for a user."""
    return await agent_access_dal.sync_user_agent_access(
        user_id=user_id,
        agents=agents,
        username=username,
        email=email,
    )


async def grant_access(
    user_id: str,
    agent_id: str,
    username: str = "",
    email: str = "",
) -> dict[str, Any]:
    """Grant a single user access to one agent."""
    import uuid
    from datetime import datetime, timezone

    data = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "agent_id": agent_id,
        "username": username,
        "email": email,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return await agent_access_dal.grant_access(data)


async def revoke_access(access_id: str) -> None:
    """Revoke a single agent-access grant."""
    deleted = await agent_access_dal.revoke_access(access_id)
    if not deleted:
        raise WorkflowBuilderError(
            f"Agent access grant '{access_id}' not found",
            status_code=404,
        )
