"""How a custom tool is reached: the rules for what may be saved together, and for where saved secrets may go.

``http`` and ``sse`` have an address, a key and headers. ``stdio`` has a command with arguments and environment
variables, which the runner service starts. No text here repeats a value that somebody entered.
"""

import re
from typing import Any

from app.models.enums import AuthMethod
from app.utils.errors import WorkflowBuilderError

NO_AUTH_METHOD = "api_key_query"  # what a row without one counts as
_OAUTH_PARTS = ("transport", "auth_method", "oauth_client_id", "oauth_client_secret", "oauth_scopes")

_OF_AN_ADDRESS: dict[str, Any] = {"url": None, "api_key": "", "headers": {}}
_OF_A_COMMAND: dict[str, Any] = {"command": None, "args": [], "env": {}}

# Only a saved tool can have these: no tool that is written into a workflow or an agent.
ONLY_OF_SAVED_TOOLS = ("headers", *_OF_A_COMMAND, "oauth_client_secret", "oauth_client")

VALUES_UNREADABLE = "The saved values of this tool cannot be read. Please enter them again."

_HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_HEADER_VALUE = re.compile(r"(?:[\x21-\x7e](?:[\x20-\x7e\t]*[\x21-\x7e])?)?")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# They belong to the connection, not to the message, so the HTTP client sets them.
_REFUSED_HEADERS = frozenset({
    "host", "content-length", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection",
    "te", "trailer", "transfer-encoding", "upgrade",
})


def signs_in_per_person(tool: dict[str, Any]) -> bool:
    """Whether a run uses the account of whom it acts for, so that nothing of it may serve another person."""
    return tool.get("auth_method") in (AuthMethod.OAUTH, AuthMethod.COMPOSIO)


def _refuse(message: str) -> None:
    raise WorkflowBuilderError(message, status_code=422)


def refuse_connected_app(*auth_methods: str | None) -> None:
    """Refuse to make, change or delete the tool of a connected app by hand."""
    if AuthMethod.COMPOSIO in auth_methods:
        _refuse("This is a connected app. An admin changes it on the page Connected apps.")


def address(url: str | None) -> str:
    return (url or "").strip().rstrip("/")


def _check_headers(headers: dict[str, str | None]) -> None:
    for name, value in headers.items():
        if not _HEADER_NAME.fullmatch(name):
            _refuse("The name of a header may only have letters, digits and signs such as '-', without spaces.")
        if name.lower() in _REFUSED_HEADERS:
            _refuse(f"The header '{name}' is set by the connection itself, so it cannot be entered.")
        if value is not None and not _HEADER_VALUE.fullmatch(value):
            _refuse(
                f"The value of the header '{name}' may only have plain letters, digits and signs, on one line "
                "and without spaces around it."
            )
    if len({name.lower() for name in headers}) < len(headers):
        _refuse("A header is there twice. Capital letters make no difference in the name of a header.")


def _check_env(env: dict[str, str | None]) -> None:
    for name, value in env.items():
        if not _ENV_NAME.fullmatch(name):
            _refuse("The name of an environment variable may only have letters, digits and '_', and begins with no digit.")
        if value is not None and "\0" in value:
            _refuse(f"The value of the environment variable '{name}' has a character that cannot be used.")


def _ensure_secret_stays(existing: dict[str, Any], sent: dict[str, Any], field: str, what: str) -> None:
    """Refuse a new address for a saved secret, unless the secret is sent too, or ``""`` to remove it."""
    value = sent.get(field)
    if existing.get(field) and value != "" and not (value or "").strip():
        _refuse(f"The URL was changed, so the saved {what} was not used for it. Please enter the {what} for the new one.")


def _merged(saved: dict[str, str], sent: dict[str, str | None] | None, moved: bool, why: str) -> dict[str, str]:
    """The values to save. None in ``sent`` keeps a saved one, but not when the tool has ``moved``: another would get it."""
    kept = saved if sent is None else {name for name, value in sent.items() if value is None}
    if unknown := [name for name in kept if name not in saved]:
        _refuse(f"There is no saved value for '{unknown[0]}'. Please enter one.")
    if moved and kept:
        _refuse(why)
    return dict(saved) if sent is None else {name: saved[name] if value is None else value for name, value in sent.items()}


def connection_fields(existing: dict[str, Any], sent: dict[str, Any], *, builtin: bool) -> dict[str, Any]:
    """The connection fields to write for a tool. ``WorkflowBuilderError`` (422) when the result could not be used.

    ``existing`` is the saved row, ``{}`` for a new tool; ``sent`` holds what the request gives, without what it leaves
    out. The fields of the other kind of connection are emptied. Whether the address may be used is for the caller to check.
    """
    before = existing.get("transport") or "http"
    kind = sent.get("transport") or before
    foreign = _OF_AN_ADDRESS if kind == "stdio" else _OF_A_COMMAND
    if builtin and (kind != "http" or any(sent.get(field) for field in ("headers", *_OF_A_COMMAND))):
        _refuse("A built-in tool has a connection of its own: it cannot get another type, a command, variables or headers.")
    if any(sent.get(field) for field in foreign):
        _refuse(
            "A tool that is started by a command has no URL, API key or headers." if kind == "stdio"
            else "A tool with a URL has no command, arguments or environment variables."
        )
    after = {**existing, **{k: v for k, v in sent.items() if k not in ("env", "headers")}, **foreign}
    fields: dict[str, Any] = {"transport": kind, **foreign}
    oauth = after.get("auth_method") == AuthMethod.OAUTH
    if oauth and (builtin or kind == "stdio"):
        _refuse("Only a custom tool with a URL can sign in with OAuth.")
    if oauth:
        fields["api_key"] = ""  # each person's own token goes there, and a key saved before must go nowhere

    if kind == "stdio":
        args = after.get("args") or []
        if not after.get("command") or not any(arg.strip() for arg in args):
            _refuse("A tool that is started by a command needs the command and at least one argument, such as the package.")
        if any("\0" in arg for arg in args):
            _refuse("An argument has a character that cannot be used.")
        _check_env(sent.get("env") or {})
        saved = existing.get("env") or {}
        other_program = (after["command"], args) != (existing.get("command"), existing.get("args") or [])
        # A variable such as UV_DEFAULT_INDEX also decides which program gets the others.
        moved = other_program or any(v is not None and saved.get(name) != v for name, v in (sent.get("env") or {}).items())
        if moved and "env" not in sent and "env" in existing.get("unreadable", ()):
            _refuse(VALUES_UNREADABLE)
        env = _merged(saved, sent.get("env"), moved, (
            "The command was changed, so the saved environment variables were not used for it. "
            "Please enter their values again, or remove them." if other_program else
            "A new or changed environment variable can change which program is started, so the other saved values were not "
            "used with it. Please enter their values again, or remove them."
        ))
        return {**fields, "command": after["command"], "args": args, **({"env": env} if moved or "env" in sent else {})}

    if "url" in sent:
        fields["url"] = sent["url"].strip() if sent["url"] else sent["url"]
    url = address(after.get("url"))
    if not url and (kind == "sse" or before == "stdio"):
        _refuse("This type of connection needs the URL of the server.")
    _check_headers(sent.get("headers") or {})
    moved = url != address(existing.get("url"))
    if moved:
        if not oauth:  # an OAuth tool sends no key, and has just lost it
            _ensure_secret_stays(existing, sent, "api_key", "API key")
        _ensure_secret_stays(existing, sent, "oauth_client_secret", "client secret")
        if "headers" not in sent and "headers" in existing.get("unreadable", ()):
            _refuse(VALUES_UNREADABLE)
    headers = _merged(
        existing.get("headers") or {}, sent.get("headers"), moved,
        "The URL was changed, so the saved headers were not used for it. Please enter their values again, or remove them.",
    )
    if after.get("api_key") and after.get("auth_method") == "bearer" and "authorization" in map(str.lower, headers):
        _refuse("The API key is already sent as the header 'Authorization'. Please remove the key or this header.")
    return {**fields, **({"headers": headers} if moved or "headers" in sent else {})}


def leads_elsewhere(existing: dict[str, Any], updates: dict[str, Any]) -> bool:
    """Whether OAuth connections and the registered client of the saved row would now be used for another server or client."""
    return address(updates.get("url", existing.get("url"))) != address(existing.get("url")) or any(
        field in updates and (updates[field] or "") != (existing.get(field) or "") for field in _OAUTH_PARTS
    )
