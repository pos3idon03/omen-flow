"""The secret that Telegram sends in a header with every update, so that the URL alone is not enough."""

import hmac
from typing import Any

from app.utils.encryption import keyed_hash

NAME = "X-Telegram-Bot-Api-Secret-Token"
# In ``watch_resource`` of a channel that was registered with ``header_secret``. An older
# registration has its key there, and Telegram sends that key until the channel is activated again.
REGISTERED = "header"


def header_secret(event_key: str) -> str:
    """Not stored: made from the key in the URL and the key of this server."""
    return keyed_hash(f"telegram-webhook:{event_key}")


def is_valid(channel: dict[str, Any], received: str) -> bool:
    allowed = [header_secret(channel["event_key"])]
    if channel.get("watch_resource") != REGISTERED:
        allowed.append(channel["event_key"])
    return any([hmac.compare_digest(received.encode(), secret.encode()) for secret in allowed])
