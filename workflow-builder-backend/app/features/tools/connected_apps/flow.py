"""Turning an app on and off, and connecting a person's account to it.

A sign-in begins here, goes to Composio and the app, and comes back to the chat app with a ``session_uri``. Composio then
says whether the person who came back is the one who began: a link that somebody passed on connects nothing. That works
only when the address of the chat app is entered in Composio's settings, so an admin connects the first account: without
the address the browser comes back with no ``session_uri``, and then nothing is connected here.
"""

import asyncio
import json
import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from postgrest.exceptions import APIError

from app.dal import connected_apps_dal as dal
from app.dal import settings_dal, tool_dal
from app.dal.tool_oauth_dal import is_account_id
from app.features.tools.connected_apps import added, composio
from app.features.tools.connected_apps.catalogue import APPS, READS, App, added_tool_id, app_of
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
_MOST_APPS = 50  # in one answer of a search
_PROPOSED = 12  # actions of a new app
_MOST_SCOPES = 60
_SCOPE = re.compile(r"[!-+\--~]{1,300}")  # what can be seen, but no comma: it stands between two of them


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


async def _app(toolkit: str) -> App:
    """A checked app, also when it is off, or an added one that is on."""
    if app := APPS.get(toolkit):
        return app
    if not (row := await tool_dal.get_tool(added_tool_id(toolkit))):
        raise _refusal("There is no such app.", 404)
    return await added.app_of_row(row)


async def _settings() -> dict[str, Any]:
    return await settings_dal.get_settings() or {}


async def _row(app: App) -> dict[str, Any]:
    if not (row := await tool_dal.get_tool(app.tool_id)):
        raise _refusal(f"{app.name} is not turned on.", 404)
    return row


# -- For admins -----------------------------------------------------------------------------------------------------


async def overview() -> dict[str, Any]:
    settings = await _settings()
    rows, stored = {str(row["id"]): row for row in await tool_dal.connected_apps()}, await dal.listed_apps()
    others = [added.shown(row, stored.get(tool_id)) for tool_id, row in rows.items() if not app_of(tool_id)]
    apps = []
    for app in [*APPS.values(), *others]:
        row = rows.get(app.tool_id)
        chosen = row["composio_actions"] if row else [action.slug for action in app.actions]
        apps.append({
            "toolkit": app.toolkit, "name": app.name, "description": app.description, "enabled": row is not None,
            "added": app.stored is not None,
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


async def available(search: str) -> dict[str, Any]:
    """What an admin can add, at most 50. Without those that are on."""
    try:
        offered = await added.offered()
    except composio.ComposioError as exc:
        raise _unavailable(exc) from None
    on, wanted = {row["composio_toolkit"] for row in await tool_dal.connected_apps()}, search.strip().lower()
    found = [
        app for toolkit, app in offered.items()
        if toolkit not in on and wanted in f"{toolkit}\n{app['name']}\n{app['description']}".lower()
    ]
    return {"apps": found[:_MOST_APPS]}


async def actions_of(toolkit: str) -> dict[str, Any]:
    """What an admin can choose for an app that is added, or can be, and the rights that its sign-in asks for."""
    if toolkit in APPS:
        raise _refusal(f"The actions of {APPS[toolkit].name} are in the list of the apps.", 409)
    row = await tool_dal.get_tool(added_tool_id(toolkit))
    try:
        about = row or await _offered(toolkit)
        (version, actions), scopes = await asyncio.gather(
            added.read_actions(toolkit),
            _rights(row) if row else composio.default_scopes(toolkit),
        )
    except composio.ComposioError as exc:
        raise _unavailable(exc) from None
    if row:
        chosen = {action.slug for action in (await added.app_of_row(row)).actions}
    else:
        chosen = set([slug for slug, action in actions.items() if action["important"] and action["kind"] == READS][:_PROPOSED])
    return {
        "toolkit": toolkit, "name": about["name"], "description": about["description"], "version": version, "scopes": scopes,
        "actions": [{**action, "chosen": slug in chosen} for slug, action in actions.items()],
    }


async def scopes_of(toolkit: str) -> dict[str, Any]:
    return {"scopes": await _rights(await _row(await _app(toolkit)))}


async def _rights(row: dict[str, Any]) -> list[str]:
    try:
        return await composio.scopes_of(row["composio_auth_config_id"])
    except composio.ComposioError as exc:
        raise _no_rights(exc, row) from None


async def _set_rights(row: dict[str, Any], scopes: list[str]) -> None:
    try:
        await composio.set_scopes(row["composio_auth_config_id"], scopes)
    except composio.ComposioError as exc:
        raise _no_rights(exc, row) from None


def _no_rights(exc: composio.ComposioError, row: dict[str, Any]) -> WorkflowBuilderError:
    """Why the rights of an app that is on were not read or changed."""
    return _refusal(f"{_gone(row)} Turn it off and {_again(row)}.", 409) if exc.status == 404 else _unavailable(exc)


def _gone(row: dict[str, Any]) -> str:
    return f"The sign-in settings of {row['name']} are gone at Composio."


def _again(row: dict[str, Any]) -> str:
    return "turn it on again" if app_of(str(row["id"])) else "add it again"


async def change_scopes(toolkit: str, scopes: list[str]) -> None:
    """For who connects from now on. An account that is connected keeps the rights that it was given."""
    app = await _app(toolkit)
    row = await _row(app)
    try:
        scopes = await _checked(scopes, app.scopes, toolkit)
    except composio.ComposioError as exc:
        raise _unavailable(exc) from None
    await _set_rights(row, scopes)


async def turn_on(toolkit: str, slugs: list[str], scopes: list[str] | None = None) -> None:
    """Turn an app on with these actions, or change the actions of one that is on. An app that we have not checked is added.

    ``scopes``: what the sign-in asks for. None leaves it as it is, and for a new app as Composio or the catalogue has it.
    """
    if not (await _settings()).get("composio_logs"):
        raise _refusal("Say first whether Composio keeps logs.", 409)
    try:
        if app := APPS.get(toolkit):
            await _turn_on_checked(app, slugs, scopes)
        else:
            await _add(toolkit, slugs, scopes)
    except composio.ComposioError as exc:
        raise _unavailable(exc) from None


async def _turn_on_checked(app: App, slugs: list[str], scopes: list[str] | None) -> None:
    if not slugs or any(app.action(slug) is None for slug in slugs):
        raise _refusal(f"Choose at least one of the actions of {app.name}.", 422)
    if scopes is not None:
        scopes = await _checked(scopes, app.scopes, app.toolkit)
    chosen = [action.slug for action in app.actions if action.slug in slugs]
    if row := await tool_dal.get_tool(app.tool_id):
        await _save(row, chosen, scopes)
    else:
        await _create(app.tool_id, app.toolkit, app.name, app.description, chosen, app.scopes if scopes is None else scopes)


async def _add(toolkit: str, slugs: list[str], scopes: list[str] | None) -> None:
    """The actions are read from Composio now, and what each of them does is taken from there and not from the browser."""
    tool_id = added_tool_id(toolkit)
    row = await tool_dal.get_tool(tool_id)
    about = row or await _offered(toolkit)
    slugs = list(dict.fromkeys(slugs))
    if not 1 <= len(slugs) <= added.MOST_ACTIONS:
        raise _refusal(f"Choose 1 to {added.MOST_ACTIONS} actions of {about['name']}.", 422)
    version, actions = await added.read_actions(toolkit)
    if gone := [slug for slug in slugs if slug not in actions]:
        raise _refusal(
            f"{about['name']} has no such action for agents, or not any more: {', '.join(gone)[:500]}. Choose again without it.", 422,
        )
    stored = [{key: value for key, value in actions[slug].items() if key != "important"} for slug in slugs]
    if len(json.dumps(stored, ensure_ascii=False)) > added.MOST_CHARACTERS:
        raise _refusal(f"The descriptions of these actions of {about['name']} are too long together: choose fewer actions.", 422)
    if scopes is not None:
        scopes = await _checked(scopes, (), toolkit)

    if not row:
        scopes = await composio.default_scopes(toolkit) if scopes is None else scopes
        await _create(tool_id, toolkit, about["name"], about["description"], slugs, scopes, (version, stored))
    else:
        await _save(row, slugs, scopes, (version, stored))


async def _save(
    row: dict[str, Any], actions: list[str], scopes: list[str] | None, definitions: tuple[str, list[dict[str, Any]]] | None = None,
) -> None:
    """Change an app that is on. The rights come last, as Composio does not take them back when the database fails."""
    try:
        if definitions:  # first: when the next step fails, agents have only what is both stored and was chosen before
            await dal.save_added_app(str(row["id"]), *definitions)
        saved = await tool_dal.update_tool(str(row["id"]), {"composio_actions": actions})
    except (APIError, httpx.HTTPError) as exc:
        logger.warning("The actions of an app were not saved: toolkit=%s error=%s", row["composio_toolkit"], _code(exc))
        saved = None
    if not saved:
        raise _refusal(f"{row['name']} was not saved, or only in part, perhaps because it was just turned off. Please try again.", 409)
    if scopes is not None:
        try:
            await _set_rights(row, scopes)
        except WorkflowBuilderError as exc:
            raise _refusal(f"The actions of {row['name']} are saved, but its rights are not. {exc.message}", exc.status_code) from None


def _code(exc: Exception) -> str:
    """For the log. The text of a database error can repeat what was to be saved."""
    return f"{type(exc).__name__} {getattr(exc, 'code', None) or ''}".strip()


async def _create(
    tool_id: str, toolkit: str, name: str, description: str, actions: list[str], scopes: Iterable[str],
    definitions: tuple[str, list[dict[str, Any]]] | None = None,
) -> None:
    """Turn it on. ``definitions``: the version and the actions of an added app. When it is not saved, nothing is left."""
    auth_config_id = await composio.create_sign_in(toolkit, scopes)
    try:
        await tool_dal.create_tool({
            "id": tool_id, "name": name, "description": description, "instructions": "", "source_tool": None,
            "url": None, "api_key": "", "transport": "http", "tool_type": "mcp", "auth_method": AuthMethod.COMPOSIO.value,
            "deep_agents": False, "composio_toolkit": toolkit, "composio_auth_config_id": auth_config_id,
            "composio_actions": actions,
        })
        if definitions:  # until they are there the app has no action
            await dal.save_added_app(tool_id, *definitions)
    except Exception as exc:
        logger.error("An app was not saved: toolkit=%s error=%s", toolkit, _code(exc))
        try:  # also when nobody knows whether the row was made, as after a lost connection
            await tool_dal.delete_app(tool_id, auth_config_id)
        except Exception as again:
            logger.error("An app that was not saved may be left in the list: toolkit=%s error=%s", toolkit, _code(again))
        await _forget_sign_in(auth_config_id)
        raise _refusal(f"{name} was not saved, perhaps because somebody else has just saved it. Please try again.", 409) from None


async def _forget_sign_in(auth_config_id: str) -> None:
    try:
        await composio.remove_sign_in(auth_config_id)
    except composio.ComposioError as exc:  # nobody can use it: no app here has it
        logger.warning("Sign-in settings without an app are left at Composio: status=%s", exc.status)


async def _offered(toolkit: str) -> dict[str, Any]:
    if not (about := (await added.offered()).get(toolkit)):
        raise _refusal("There is no such app.", 404)
    return about


async def _checked(scopes: list[str], usual: Iterable[str], toolkit: str) -> list[str]:
    """The rights without doubles. ``usual``: those of a checked app. For an added one Composio knows them."""
    if len(scopes) > _MOST_SCOPES or not all(_SCOPE.fullmatch(scope) for scope in scopes):
        raise _refusal(f"Enter at most {_MOST_SCOPES} rights, each up to 300 characters without spaces and commas.", 422)
    if not scopes and (usual or await composio.default_scopes(toolkit)):
        raise _refusal("Enter at least one right: this app has no sign-in without any.", 422)
    return list(dict.fromkeys(scopes))


async def turn_off(toolkit: str) -> None:
    """Also ends the access to every account that people have connected to it."""
    app = await _app(toolkit)
    await dal.delete_connections(app.tool_id)
    await tool_dal.delete_tool(app.tool_id)


# -- For everybody --------------------------------------------------------------------------------------------------


async def accounts_of(user_id: str, *, is_admin: bool) -> dict[str, Any]:
    """The apps that are on, and whether this person has connected an account to each."""
    settings = await _settings()
    mine = {str(c["tool_id"]): c for c in await dal.connections_of(user_id)}
    accounts = []
    stored = await dal.listed_apps()
    for row in await tool_dal.connected_apps():
        tool_id = str(row["id"])
        app, connection = app_of(tool_id) or added.shown(row, stored.get(tool_id)), mine.get(tool_id) or {}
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
    app = await _app(toolkit)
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
        if exc.status == 404:  # waiting does not help
            raise _refusal(f"{_gone(row)} An admin must turn it off and {_again(row)}.", 409) from None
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
    if not (row := await tool_dal.get_tool(str(connection["tool_id"]))):
        raise _refusal(SIGN_IN_GONE, 400)  # turned off meanwhile
    app = await added.app_of_row(row)
    label = await _label(app, user_id, account_id)
    if not await dal.set_status(connection["id"], "active", account_label=label):
        raise _refusal(SIGN_IN_GONE, 400)  # deleted meanwhile, and so it is being removed
    if not (await _settings()).get("composio_checked_at"):
        await settings_dal.upsert_settings({"composio_checked_at": _now()})
    return {"toolkit": app.toolkit, "name": app.name, "label": label}


async def _label(app: App, user_id: str, account_id: str) -> str:
    """Whose account it is, as the app says. Only shown: without it the account works all the same.

    Of an added app nobody knows which action says so.
    """
    if not app.profile:
        return ""
    try:
        answer = await composio.execute(app.profile, app.version, user_id, account_id, {}, seconds=15)
        data = answer.get("data") or {}
        return next((str(data[key]) for key in app.profile_keys if data.get(key)), "")[:200]
    except Exception as exc:
        logger.warning("The name of an account was not read: toolkit=%s error=%s", app.toolkit, type(exc).__name__)
        return ""


async def disconnect(toolkit: str, user_id: str) -> None:
    if connection := await dal.connection_of((await _app(toolkit)).tool_id, user_id):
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
