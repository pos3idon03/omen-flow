"""The apps that an admin adds from Composio's list, without a deployment. Nobody has checked these for us.

So what an action does is read from Composio's hints, and in doubt it asks: only what says that it reads, and nothing
else, needs no approval, and no builder can turn off the approval of any other. The actions are read once, when the admin
saves, and stored with their version. An agent gets only what is stored, and Composio is not asked for it again.
"""

import hashlib
import json
import re
import time
from collections import Counter
from typing import Any

from app.dal import connected_apps_dal
from app.features.tools.connected_apps import composio
from app.features.tools.connected_apps.catalogue import ALWAYS, APPS, READS, Action, App, Kind, app_of
from app.utils.tool_outcome import changes_outside

MOST_ACTIONS = 30
MOST_CHARACTERS = 300_000  # of the stored actions of one app
_DESCRIPTION = 1500  # characters that an agent reads of an action
_NAME = 64  # characters that every model takes as the name of a tool
_KEPT_SECONDS = 600  # the list of apps, so that a search does not ask Composio for each letter

_TOOLKIT, _ACTION = re.compile(r"[a-z0-9_]{1,64}"), re.compile(r"[A-Z0-9_]{1,128}")  # both become part of an address
_CHANGING = {"createHint", "updateHint", "destructiveHint", "deleteHint"}
# So begins the name of an action that changes something, whatever its hints say. Only the first word: what follows can be
# what is read, as in LIST_POST_COMMENTS.
_CHANGES = frozenset("""
    CREATE UPDATE DELETE SEND REMOVE ADD SET INVITE CANCEL ARCHIVE MOVE PATCH PUT UPLOAD REPLY MERGE MANAGE CONNECT AUTHORIZE
    ENABLE DISABLE START STOP PUBLISH APPROVE REVOKE TRIGGER RESET ASSIGN SHARE INSERT REPLACE RENAME CLOSE SUBMIT TRANSFER
    PAY REFUND MARK SUBSCRIBE UNSUBSCRIBE WATCH SYNC IMPORT REFRESH REGISTER POST
""".split())
# Whose account is used is not for an agent to say, and it has no files to give. The last three LangChain takes for itself:
# they would never reach the app.
_NEVER = {"user_id", "from_email", "from_address", "hs_attachment_ids", "config", "run_manager", "self"}

_kept: tuple[float, str, dict[str, dict[str, Any]]] | None = None  # when, from which address, and what


# -- What Composio says ---------------------------------------------------------------------------------------------


def _line(text: Any, most: int) -> str:
    """Foreign text for people: one line, not longer than this."""
    return " ".join(str(text or "").split())[:most]


async def offered() -> dict[str, dict[str, Any]]:
    """The apps that can be added, by toolkit, the most used first: those with a sign-in of Composio's own."""
    global _kept
    address = composio.address()
    if not _kept or _kept[1] != address or time.monotonic() - _kept[0] > _KEPT_SECONDS:
        # ``deprecated`` of a toolkit is no yes or no: it holds an old id, also for apps that work.
        found = {
            slug: {
                "toolkit": slug, "name": _line(item.get("name"), 100) or slug,
                "description": _line((item.get("meta") or {}).get("description"), 500),
                "actions_count": int((item.get("meta") or {}).get("tools_count") or 0),
            }
            for item in await composio.toolkits()
            if _TOOLKIT.fullmatch(slug := str(item.get("slug"))) and slug not in APPS and not item.get("no_auth")
            and "OAUTH2" in (item.get("composio_managed_auth_schemes") or [])
        }
        _kept = (time.monotonic(), address, found)
    return _kept[2]


def _kind(toolkit: str, slug: str, tags: list[str]) -> Kind:
    says_it_changes = slug.removeprefix(f"{toolkit.upper()}_").split("_")[0] in _CHANGES
    return READS if "readOnlyHint" in tags and not _CHANGING & set(tags) and not says_it_changes else ALWAYS


async def read_actions(toolkit: str) -> tuple[str, dict[str, dict[str, Any]]]:
    """The newest version of an app, and its actions that agents can use, by slug, as they are stored.

    ``important`` is not stored: whether Composio proposes the action.
    """
    items = await composio.actions(toolkit)
    version = next((str(item["version"]) for item in items if item.get("version")), "")
    actions = {}
    for item in items:
        slug, tags = str(item.get("slug")), item.get("tags") or []
        if not version or item.get("version") != version or item.get("is_deprecated") or not _ACTION.fullmatch(slug):
            continue
        try:
            schema = arguments(item.get("input_parameters") or {})
        except ValueError:  # it needs what agents cannot give, such as a file
            continue
        actions[slug] = {
            "slug": slug, "label": _line(item.get("name"), 100) or slug, "kind": _kind(toolkit, slug, tags),
            "description": str(item.get("description") or "").strip()[:_DESCRIPTION], "input_schema": schema,
            "important": "important" in tags,
        }
    return version, actions


def _short(schema: Any) -> Any:
    """Without what is only for Composio's own pages: every agent pays for it in each call of its model."""
    if isinstance(schema, list):
        return [_short(part) for part in schema]
    if not isinstance(schema, dict):
        return schema
    return {
        key: _short(value) for key, value in schema.items()
        if not key.startswith("human_parameter_") and not (key == "title" and isinstance(value, str))
    }


def _takes_a_file(value: Any, defs: dict[str, Any], seen: frozenset[str] = frozenset()) -> bool:
    text = json.dumps(value)
    named = set(re.findall(r'"#/\$defs/([^"]+)"', text)) - seen
    return "file_uploadable" in text or any(_takes_a_file(defs.get(name), defs, seen | named) for name in named)


def arguments(schema: dict[str, Any], only: tuple[str, ...] = ()) -> dict[str, Any]:
    """The arguments of an action as agents get them, or ``only`` these. ``ValueError`` when it needs another one."""
    properties, defs = schema.get("properties") or {}, schema.get("$defs") or {}
    if unknown := [name for name in only if name not in properties]:
        raise ValueError(f"has no {unknown}")
    kept = {
        name: value for name, value in properties.items()
        if name not in _NEVER and not _takes_a_file(value, defs) and (not only or name in only)
    }
    required = schema.get("required") or []
    if missing := set(required) - set(kept):
        raise ValueError(f"needs {missing}")
    made = {"type": "object", "properties": kept, "required": list(required)}
    if "#/$defs/" in json.dumps(kept):
        made["$defs"] = defs
    return _short(made)


# -- What is stored -------------------------------------------------------------------------------------------------


async def app_of_row(row: dict[str, Any]) -> App:
    """The connected app whose row of ``tools`` this is."""
    tool_id = str(row["id"])
    return app_of(tool_id) or made(row, await connected_apps_dal.added_app(tool_id))


def made(row: dict[str, Any], saved: dict[str, Any] | None) -> App:
    """An added app as agents use it. An action that is not stored, or was not chosen in its row of ``tools``, does not exist.

    The two are not saved at once, so either can be older than the other.
    """
    actions = (saved or {}).get("actions") or []
    return _app(row, saved, actions, {a["slug"]: {key: a[key] for key in ("description", "input_schema")} for a in actions})


def shown(row: dict[str, Any], saved: dict[str, Any] | None) -> App:
    """The same for a list that people read, from ``listed`` and without definitions. Never for an agent."""
    return _app(row, saved, (saved or {}).get("listed") or [], {})


def _app(row: dict[str, Any], saved: dict[str, Any] | None, actions: list[dict[str, Any]], stored: dict[str, Any]) -> App:
    chosen = {a["slug"]: a for a in actions if a["slug"] in row["composio_actions"]}
    kinds: dict[str, Kind] = {slug: READS if a["kind"] == READS else ALWAYS for slug, a in chosen.items()}
    names = _names(kinds)
    return App(
        toolkit=row["composio_toolkit"], name=row["name"], description=row["description"],
        version=(saved or {}).get("version") or "", scopes=(), profile="", profile_keys=(),
        actions=tuple(Action(slug, a["label"], kinds[slug], called=names[slug]) for slug, a in chosen.items()),
        stored=stored,
    )


def _names(kinds: dict[str, Kind]) -> dict[str, str]:
    """What agents call each action. Two of one name would be one tool, with the approval of only one of them."""
    names = {slug: _called(slug, kind) for slug, kind in kinds.items()}
    times = Counter(names.values())
    return {  # who has its own name keeps it, whatever the order
        slug: name if times[name] == 1 or name == slug.lower() else _execute(_hashed(slug.lower(), _NAME - 8))
        for slug, name in names.items()
    }


def _hashed(name: str, most: int) -> str:
    return f"{name[:most - 9]}_{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def _fitting(name: str, most: int) -> str:
    return name if len(name) <= most else _hashed(name, most)


def _execute(name: str) -> str:
    return f"{name}_execute"


def _called(slug: str, kind: Kind) -> str:
    """The name for agents. What a run has done is judged by the names of its tools, so one that may change something
    must not look like reading."""
    name = _fitting(slug.lower(), _NAME)
    return name if kind == READS or changes_outside(name) else _execute(_fitting(slug.lower(), _NAME - 8))
