"""The history is never deleted, so no key may get into it. A restore takes the keys that the agent has now."""

import re
from typing import Any

from app.features.exchange.sanitizer import plain_address
from app.features.tools.connection import ONLY_OF_SAVED_TOOLS

_SECRET = re.compile(r"(^|_)(api_?key|secret|password|token|credentials?|authorization)$", re.IGNORECASE)
_ADDRESS = {"url", "base_url", "api_base"}
_PLACE = _ADDRESS | {"config_id", "vendor_name", "type", "transport"}  # where a key is sent


def without_secrets(value: Any) -> Any:
    if isinstance(value, list):
        return [without_secrets(v) for v in value]
    if not isinstance(value, dict):
        return value
    return {
        k: plain_address(v) if k in _ADDRESS and isinstance(v, str) else without_secrets(v)
        for k, v in value.items() if not _is_secret(k, v)
    }


def with_secrets_of(now: Any, old: Any) -> Any:
    """``old``, which has no secrets, with those of ``now``. A key only goes back to the address that it is for."""
    if isinstance(old, list) and isinstance(now, list):
        by_id = {v["id"]: v for v in now if isinstance(v, dict) and isinstance(v.get("id"), str)}
        return [with_secrets_of(by_id.get(v.get("id")), v) if isinstance(v, dict) else v for v in old]
    if not isinstance(old, dict) or not isinstance(now, dict):
        return old
    restored = {k: with_secrets_of(now.get(k), v) for k, v in old.items()}
    holds_any = any(_is_secret(k, v) or (k in _ADDRESS and v) for k, v in now.items())
    if holds_any and _place(old) == _place(without_secrets(now)):
        restored |= {k: v for k, v in now.items() if _is_secret(k, v) or (k in _ADDRESS and k in old)}
    elif _place(old) != _place(without_secrets(now)) and any(k in _PLACE for k in (*old, *now)):
        return old  # also a key further inside may be for the address that is named here
    return restored


def _is_secret(key: str, value: Any) -> bool:
    return (key in ONLY_OF_SAVED_TOOLS or bool(_SECRET.search(key))) and bool(value) and not isinstance(value, (bool, int, float))


def _place(value: dict[str, Any]) -> list[tuple[str, str]]:
    """The address, vendor and saved model that are named here and in what is directly inside."""
    found = []
    for k, v in value.items():
        if isinstance(v, dict):
            found += [(f"{k}.{inner}", str(x)) for inner, x in v.items() if inner in _PLACE and x]
        elif k in _PLACE and v:
            found.append((k, str(v)))
    return sorted(found)
