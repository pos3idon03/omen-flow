"""Turning an app on and off, and connecting a person's account to it.

A sign-in begins here, goes to Composio and the app, and comes back to the chat app with a ``session_uri``. Composio then
says whether the person who came back is the one who began: a link that somebody passed on connects nothing. That works
only when the address of the chat app is entered in Composio's settings, so an admin connects the first account: without
the address the browser comes back with no ``session_uri``, and then nothing is connected here.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from postgrest.exceptions import APIError

from app.dal import connected_apps_dal as dal
from app.dal import settings_dal, tool_dal
from app.dal.tool_oauth_dal import is_account_id
from app.features.tools.connected_apps import composio
from app.features.tools.connected_apps.catalogue import APPS, App, app_of
from app.features.tools.oauth.flow import redirect_uris
from app.models.enums import AuthMethod
from app.utils.encryption import decrypt_value
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)

SIGN_IN_GONE = "This sign-in has expired, was already used, or was started by somebody else. Please connect again."
NOT_COMPLETED = "The sign-in was not completed, so nothing was connected. Please connect again."
NO_CHECK = (
    "Nothing was connected: Composio did not let the app check who signed in. An admin must enter the address of this page "
    "in Composio's settings first, as the page Connected apps in the builder shows."
)
_SIGN_IN_TIME = timedelta(hours=1)  # Composio's link ends long before
_REMOVALS_AT_ONCE = 20
_LONGEST_WAIT = timedelta(hours=6)


def _refusal(message: str, status: int) -> WorkflowBuilderError:
    return WorkflowBuilderError(message, status_code=status)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _unavailable(exc: composio.ComposioError) -> WorkflowBuilderError:
    """For people. What Composio said is for the log, as it is about this installation and not about them."""
    logger.error("Composio refused or did not answer: status=%s said=%s", exc.status, exc.said)
    if exc.status in (401, 402, 403):
        return _refusal("Composio does not accept this installation at the moment. An admin must look at its account there.", 502)
    return _refusal("Composio could not be reached, or could not do this. Please try again later.", 502)


def verifier_address() -> str:
    """Where Composio sends the browser back. An admin enters it there once."""
    return redirect_uris()["chat"]


def _app(toolkit: str) -> App:
    if not (app := APPS.get(toolkit)):
        raise _refusal("There is no such app.", 404)
    return app


async def _settings() -> dict[str, Any]:
    return await settings_dal.get_settings() or {}


async def _row(app: App) -> dict[str, Any]:
    if not (row := await tool_dal.get_tool(app.tool_id)):
        raise _refusal(f"{app.name} is not turned on.", 404)
    return row


# -- For admins -----------------------------------------------------------------------------------------------------


async def overview() -> dict[str, Any]:
    settings = await _settings()
    rows = {str(row["id"]): row for row in await tool_dal.get_tools_by_ids([app.tool_id for app in APPS.values()])}
    apps = []
    for app in APPS.values():
        row = rows.get(app.tool_id)
        chosen = row["composio_actions"] if row else [action.slug for action in app.actions]
        apps.append({
            "toolkit": app.toolkit, "name": app.name, "description": app.description, "enabled": row is not None,
            "connected_people": await dal.count_people(app.tool_id) if row else 0,
            "actions": [
                {"slug": action.slug, "label": action.label, "kind": action.kind, "chosen": action.slug in chosen}
                for action in app.actions
            ],
        })
    return {
        "available": True, "region": composio.region(), "verifier_address": verifier_address(),
        "logs": settings.get("composio_logs") or "", "logs_by": settings.get("composio_logs_by") or "",
        "logs_at": settings.get("composio_logs_at"), "checked": bool(settings.get("composio_checked_at")), "apps": apps,
    }


async def say_logs(logs: str, who: str) -> None:
    """Whether Composio keeps logs with what agents read and write there. It is set at Composio: here it is only said."""
    await settings_dal.upsert_settings({"composio_logs": logs, "composio_logs_by": who, "composio_logs_at": _now()})


async def turn_on(toolkit: str, slugs: list[str]) -> None:
    """Turn an app on with these actions, or change the actions of one that is on."""
    app = _app(toolkit)
    if not (await _settings()).get("composio_logs"):
        raise _refusal("Say first whether Composio keeps logs.", 409)
    if not slugs or any(app.action(slug) is None for slug in slugs):
        raise _refusal(f"Choose at least one of the actions of {app.name}.", 422)
    actions = [action.slug for action in app.actions if action.slug in slugs]
    if await tool_dal.update_tool(app.tool_id, {"composio_actions": actions}):
        return
    try:
        auth_config_id = await composio.create_sign_in(toolkit, app.scopes)
    except composio.ComposioError as exc:
        raise _unavailable(exc) from None
    await tool_dal.create_tool({
        "id": app.tool_id, "name": app.name, "description": app.description, "instructions": "", "source_tool": None,
        "url": None, "api_key": "", "transport": "http", "tool_type": "mcp", "auth_method": AuthMethod.COMPOSIO.value,
        "deep_agents": False, "composio_toolkit": toolkit, "composio_auth_config_id": auth_config_id,
        "composio_actions": actions,
    })


async def turn_off(toolkit: str) -> None:
    """Also ends the access to every account that people have connected to it."""
    app = _app(toolkit)
    await dal.delete_connections(app.tool_id)
    await tool_dal.delete_tool(app.tool_id)


# -- For everybody --------------------------------------------------------------------------------------------------


async def accounts_of(user_id: str, *, is_admin: bool) -> dict[str, Any]:
    """The apps that are on, and whether this person has connected an account to each."""
    settings = await _settings()
    mine = {str(c["tool_id"]): c for c in await dal.connections_of(user_id)}
    accounts = []
    for row in await tool_dal.get_tools_by_ids([app.tool_id for app in APPS.values()]):
        app, connection = app_of(str(row["id"])), mine.get(str(row["id"])) or {}
        status = connection.get("status")
        accounts.append({
            "toolkit": app.toolkit, "name": app.name, "description": app.description,
            "status": status if status in ("active", "expired") else "none", "label": connection.get("account_label") or "",
            "actions": [action.label for action in app.actions if action.slug in row["composio_actions"]],
        })
    return {
        "accounts": sorted(accounts, key=lambda account: account["name"]), "region": composio.region(),
        "logs": settings.get("composio_logs") or "",
        "can_connect": is_account_id(user_id) and (is_admin or bool(settings.get("composio_checked_at"))),
    }


async def start(toolkit: str, user_id: str, *, is_admin: bool) -> str:
    """The address where the browser signs in."""
    app = _app(toolkit)
    if not is_account_id(user_id):
        raise _refusal("Only a signed-in account of this app can connect an account to an app.", 400)
    row = await _row(app)
    if not is_admin and not (await _settings()).get("composio_checked_at"):
        raise _refusal("An admin must connect an account first, to check the settings.", 409)
    before = await dal.connection_of(app.tool_id, user_id)
    if before and before["status"] == "active":
        raise _refusal(f"You have connected an account to {app.name}. Disconnect it first.", 409)
    if before:
        await dal.delete_connection(before["id"])
    try:
        address, account_id = await composio.create_link(row["composio_auth_config_id"], user_id, verifier_address())
    except composio.ComposioError as exc:
        raise _unavailable(exc) from None
    try:
        await dal.add_pending(app.tool_id, user_id, account_id)
    except APIError as exc:  # started twice at the same moment, or turned off meanwhile
        logger.warning("A sign-in was not kept: toolkit=%s code=%s", toolkit, exc.code)
        await dal.add_removal(account_id)
        raise _refusal("This sign-in was started twice. Please connect again.", 409) from None
    return address


async def finish(session_uri: str, user_id: str, *, failed: bool) -> dict[str, str]:
    """Connect the account that this person has just signed in with. Only one that they began here."""
    pending = [c for c in await dal.connections_of(user_id) if c["status"] == "pending"]
    if failed:  # which of them is not known: the next try replaces it, or the repairs remove it
        raise _refusal(NOT_COMPLETED, 409)
    if not session_uri:
        for connection in pending:
            await dal.delete_connection(connection["id"])
        raise _refusal(NO_CHECK if pending else NOT_COMPLETED, 409)
    try:
        account_id = await composio.complete_sign_in(session_uri, user_id)
    except composio.ComposioError as exc:
        if exc.status in (400, 403, 404, 409, 410, 422):
            raise _refusal(SIGN_IN_GONE, 400) from None
        raise _unavailable(exc) from None
    connection = next((c for c in pending if c["connected_account_id"] == account_id), None)
    if not connection:
        await dal.add_removal(account_id)
        raise _refusal(SIGN_IN_GONE, 400)
    app = app_of(str(connection["tool_id"]))
    label = await _label(app, user_id, account_id)
    if not await dal.set_status(connection["id"], "active", account_label=label):
        raise _refusal(SIGN_IN_GONE, 400)  # deleted meanwhile, and so it is being removed
    if not (await _settings()).get("composio_checked_at"):
        await settings_dal.upsert_settings({"composio_checked_at": _now()})
    return {"toolkit": app.toolkit, "name": app.name, "label": label}


async def _label(app: App, user_id: str, account_id: str) -> str:
    """Whose account it is, as the app says. Only shown: without it the account works all the same."""
    try:
        answer = await composio.execute(app.profile, app.version, user_id, account_id, {}, seconds=15)
        data = answer.get("data") or {}
        return next((str(data[key]) for key in app.profile_keys if data.get(key)), "")[:200]
    except Exception as exc:
        logger.warning("The name of an account was not read: toolkit=%s error=%s", app.toolkit, type(exc).__name__)
        return ""


async def disconnect(toolkit: str, user_id: str) -> None:
    if connection := await dal.connection_of(_app(toolkit).tool_id, user_id):
        await dal.delete_connection(connection["id"])


# -- By itself ------------------------------------------------------------------------------------------------------


async def remove_ended() -> None:
    """End the access of what was disconnected, at the app and at Composio. What fails is tried again later."""
    if not composio.available():
        return
    await dal.delete_unfinished(_SIGN_IN_TIME)
    for removal in await dal.due_removals(_REMOVALS_AT_ONCE):
        try:
            await composio.remove(decrypt_value(removal["connected_account_id"]))
        except Exception as exc:
            attempts = removal["attempts"] + 1
            # 1 minute, then twice as long each time.
            await dal.put_off_removal(removal["id"], attempts, min(timedelta(minutes=2 ** min(attempts - 1, 10)), _LONGEST_WAIT))
            logger.warning("An account was not removed at Composio yet: attempts=%s error=%s", attempts, exc)
        else:
            await dal.delete_removal(removal["id"])
