"""Keep the Telegram webhook secret out of request logs.

The last segment of ``/webhooks/telegram/<secret>`` is the only check on
inbound Telegram updates, so it must not reach a log line.
"""

import logging
from typing import Any

_PREFIX = "/webhooks/telegram/"


def mask_path(path: str) -> str:
    """Mask the last segment of a Telegram webhook path (query string kept)."""
    if not isinstance(path, str) or not path.startswith(_PREFIX):
        return path
    rest = path[len(_PREFIX):]
    segment, sep, tail = rest.partition("?")
    return f"{_PREFIX}***{sep}{tail}"


class MaskWebhookPathFilter(logging.Filter):
    """Mask webhook paths in uvicorn access records (path is ``args[2]``)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args: Any = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            record.args = (*args[:2], mask_path(args[2]), *args[3:])
        return True
