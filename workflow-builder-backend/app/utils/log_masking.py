"""Keep the secrets of webhooks and of links to files out of request logs.

The last segment of ``/webhooks/telegram/<secret>`` is the only check on
inbound Telegram updates, and the key in ``/webhooks/slack/<key>/...`` is the
address of one Slack channel, so neither may reach a log line. Nor may a link
to a stored file: its token opens the file, and its path holds the name of it.
"""

import logging
from urllib.parse import unquote
from typing import Any

_PREFIX = "/webhooks/telegram/"
_SLACK_PREFIX = "/webhooks/slack/"
_STORED_FILES = "/storage/v1/object/sign/"


_SLACK_ROUTES = ("events", "interactivity")


def _plain(text: str) -> str:
    """``text`` with everything outside printable ASCII written as %XX (UTF-8 bytes).

    That includes C0 and C1 controls (\x85, \x9b) and line separators, so the
    result fits on one log line.
    """
    return "".join(
        c if " " <= c <= "~" else "".join(f"%{b:02X}" for b in c.encode("utf-8", "replace"))
        for c in text
    )


def _safe_query(query: str) -> str:
    """The original query when it is plain printable ASCII, else nothing."""
    ok = query.isascii() and query.isprintable() and " " not in query
    return f"?{query}" if query and ok else ""


def mask_path(path: str) -> str:
    """Mask the secret in a webhook path, and which file a link to a stored one opens.

    The decoded path is used only to recognise a webhook path, so
    /webhooks/%74elegram/<key> is masked too. Nothing decoded is ever
    returned: a non-webhook path comes back as it was (control characters
    written as %XX), and a webhook path becomes its known prefix plus ``***``,
    a known Slack route name and the original query when that is plain text.
    """
    if not isinstance(path, str):
        return path
    raw_path, _, raw_query = path.partition("?")
    decoded = unquote(raw_path) if "%" in raw_path else raw_path
    query = _safe_query(raw_query)
    if decoded.startswith(_PREFIX):
        return f"{_PREFIX}***{query}"
    if decoded.startswith(_SLACK_PREFIX):
        _key, _, route = decoded[len(_SLACK_PREFIX):].partition("/")
        suffix = f"/{route}" if route in _SLACK_ROUTES else ""
        return f"{_SLACK_PREFIX}***{suffix}{query}"
    if _STORED_FILES in decoded:
        return f"{_STORED_FILES}***"
    return _plain(path)


class MaskWebhookPathFilter(logging.Filter):
    """Mask the paths in uvicorn access records (path is ``args[2]``)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args: Any = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            record.args = (*args[:2], mask_path(args[2]), *args[3:])
        return True
