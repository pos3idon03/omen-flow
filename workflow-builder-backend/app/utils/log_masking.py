"""Keep webhook secrets out of request logs.

The last segment of ``/webhooks/telegram/<secret>`` is the only check on
inbound Telegram updates, and the key in ``/webhooks/slack/<key>/...`` is the
address of one Slack channel, so neither may reach a log line.
"""

import logging
from urllib.parse import unquote
from typing import Any

_PREFIX = "/webhooks/telegram/"
_SLACK_PREFIX = "/webhooks/slack/"


def mask_path(path: str) -> str:
    """Mask the secret in a webhook path (rest of the path and query kept)."""
    if not isinstance(path, str):
        return path
    # Match on the decoded path so /webhooks/%74elegram/<key> is masked too.
    path = unquote(path) if "%" in path else path
    if path.startswith(_PREFIX):
        rest = path[len(_PREFIX):]
        segment, sep, tail = rest.partition("?")
        return f"{_PREFIX}***{sep}{tail}"
    if path.startswith(_SLACK_PREFIX):
        rest = path[len(_SLACK_PREFIX):]
        route, query_sep, query = rest.partition("?")
        _key, slash, remainder = route.partition("/")
        return f"{_SLACK_PREFIX}***{slash}{remainder}{query_sep}{query}"
    return path


class MaskWebhookPathFilter(logging.Filter):
    """Mask webhook paths in uvicorn access records (path is ``args[2]``)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args: Any = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            record.args = (*args[:2], mask_path(args[2]), *args[3:])
        return True
