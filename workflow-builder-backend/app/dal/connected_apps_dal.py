"""Data access for connected apps: which account of an app each person has connected, and which are still to be removed
at Composio. The id of an account there is encrypted, as whoever has it and the key can use the account.
And the actions of the apps that an admin has added, as Composio gave them.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.dal.database import db_manager
from app.dal.tool_oauth_dal import is_account_id
from app.utils.encryption import decrypt_value, encrypt_value

CONNECTIONS = "composio_connections"
ADDED = "composio_added_apps"
REMOVALS = "composio_removals"  # a trigger adds each connection that is deleted, whatever deletes it


def _read(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "connected_account_id": decrypt_value(row["connected_account_id"])}


async def connection_of(tool_id: str, user_id: str) -> dict[str, Any] | None:
    if not is_account_id(user_id):
        return None
    rows = db_manager.table(CONNECTIONS).select("*").eq("tool_id", tool_id).eq("user_id", user_id).execute().data
    return _read(rows[0]) if rows else None


async def connections_of(user_id: str) -> list[dict[str, Any]]:
    if not is_account_id(user_id):
        return []
    return [_read(row) for row in db_manager.table(CONNECTIONS).select("*").eq("user_id", user_id).execute().data]


async def count_people(tool_id: str) -> int:
    """How many have connected an account to this app, also when its access has ended."""
    query = db_manager.table(CONNECTIONS).select("id", count="exact").eq("tool_id", tool_id).neq("status", "pending")
    return query.limit(1).execute().count or 0


async def add_pending(tool_id: str, user_id: str, account_id: str) -> None:
    db_manager.table(CONNECTIONS).insert({
        "tool_id": tool_id, "user_id": user_id, "connected_account_id": encrypt_value(account_id), "status": "pending",
    }).execute()


async def set_status(connection_id: str, status: str, **more: Any) -> bool:
    """False when the connection was deleted meanwhile."""
    changes = {"status": status, "updated_at": "now()", **more}
    return bool(db_manager.table(CONNECTIONS).update(changes).eq("id", connection_id).execute().data)


async def delete_connection(connection_id: str) -> None:
    db_manager.table(CONNECTIONS).delete().eq("id", connection_id).execute()


async def delete_connections(tool_id: str) -> None:
    db_manager.table(CONNECTIONS).delete().eq("tool_id", tool_id).execute()


async def delete_unfinished(older_than: timedelta) -> None:
    """Sign-ins that nobody has come back from."""
    before = (datetime.now(UTC) - older_than).isoformat()
    db_manager.table(CONNECTIONS).delete().eq("status", "pending").lt("created_at", before).execute()


async def add_removal(account_id: str) -> None:
    """For an account at Composio that no connection stands for."""
    db_manager.table(REMOVALS).insert({
        "connected_account_id": encrypt_value(account_id), "attempts": 0, "next_try_at": datetime.now(UTC).isoformat(),
    }).execute()


async def due_removals(limit: int) -> list[dict[str, Any]]:
    now = datetime.now(UTC).isoformat()
    query = db_manager.table(REMOVALS).select("*").lte("next_try_at", now).order("next_try_at").limit(limit)
    return query.execute().data


async def delete_removal(removal_id: str) -> None:
    db_manager.table(REMOVALS).delete().eq("id", removal_id).execute()


async def put_off_removal(removal_id: str, attempts: int, wait: timedelta) -> None:
    db_manager.table(REMOVALS).update({
        "attempts": attempts, "next_try_at": (datetime.now(UTC) + wait).isoformat(),
    }).eq("id", removal_id).execute()


async def added_app(tool_id: str) -> dict[str, Any] | None:
    rows = db_manager.table(ADDED).select("*").eq("tool_id", tool_id).execute().data
    return rows[0] if rows else None


async def listed_apps() -> dict[str, dict[str, Any]]:
    """All added apps by the id of their tool, for lists that people read: ``listed`` has their actions without definitions."""
    return {str(row["tool_id"]): row for row in db_manager.table(ADDED).select("tool_id,version,listed").execute().data}


async def added_apps_saved_at(tool_ids: list[str]) -> dict[str, str]:
    """When the actions of those of these apps that were added were last saved."""
    if not tool_ids:
        return {}
    rows = db_manager.table(ADDED).select("tool_id,updated_at").in_("tool_id", tool_ids).execute().data
    return {str(row["tool_id"]): str(row["updated_at"]) for row in rows}


async def save_added_app(tool_id: str, version: str, actions: list[dict[str, Any]]) -> None:
    listed = [{key: action[key] for key in ("slug", "label", "kind")} for action in actions]
    db_manager.table(ADDED).upsert({
        "tool_id": tool_id, "version": version, "actions": actions, "listed": listed, "updated_at": datetime.now(UTC).isoformat(),
    }, on_conflict="tool_id").execute()
