"""Encrypt, hide and read the secrets stored in ``trigger_channels.config``.

Secret fields are stored as Fernet ciphertext. They are never returned by the
API (``redact_config``) and never logged: callers that build URLs from a
secret must catch transport errors and log only the exception type, or run the
text through ``scrub``.
"""

import re
from typing import Any

from app.utils.encryption import decrypt_value, encrypt_value
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)

SECRET_FIELDS: dict[str, tuple[str, ...]] = {
    "telegram": ("bot_token",),
    "slack": ("bot_token", "signing_secret"),
}

# Every secret name any channel type uses. A channel type that does not use a
# name never stores or returns it; a type with no entry above is treated as
# using all of them.
_ALL_SECRET_FIELDS: tuple[str, ...] = tuple(
    dict.fromkeys(f for fields in SECRET_FIELDS.values() for f in fields)
)
_ALL_FLAGS = frozenset(f"{f}_set" for f in _ALL_SECRET_FIELDS)

# Keys only the server writes (via merge_config's ``server_values``).
SENDER_FIELD = "owner_sender_id"  # who may write to a personal bot (see ``pairing``)
SERVER_FIELDS: tuple[str, ...] = ("bot_user_id", "bot_name", "team_id", "team_name", SENDER_FIELD)


_PRINTABLE_ASCII = re.compile(r"[\x21-\x7e]+")


def _secret_fields(channel_type: str) -> tuple[str, ...]:
    return SECRET_FIELDS.get(channel_type, _ALL_SECRET_FIELDS)


def merge_config(
    channel_type: str,
    stored: dict[str, Any],
    incoming: dict[str, Any],
    *,
    server_values: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the config to persist after a create or edit.

    - A secret in ``incoming`` that is a non-blank string is always encrypted
      and replaces the stored one; after trimming it must be printable ASCII
      without spaces, else a 400 that does not show it. A missing, null or blank value keeps the
      stored ciphertext. Any other type raises a 400 naming the field only.
    - Secret names the channel type does not use, and all ``<field>_set``
      keys, are dropped from both stored and incoming.
    - ``SERVER_FIELDS`` from ``incoming`` are ignored; the stored ones are
      kept. The server sets them through ``server_values``.
    - Other incoming keys replace the stored ones with the same name.
    - Stored non-secret keys missing from ``incoming`` are kept, so a client
      cannot delete a non-secret key by omitting it.
    """
    fields = _secret_fields(channel_type)
    unused = set(_ALL_SECRET_FIELDS) - set(fields)
    incoming = incoming or {}

    merged = {
        k: v for k, v in (stored or {}).items() if k not in _ALL_FLAGS and k not in unused
    }
    for key, value in incoming.items():
        if key in _ALL_FLAGS or key in _ALL_SECRET_FIELDS or key in SERVER_FIELDS:
            continue
        merged[key] = value

    for field in fields:
        value = incoming.get(field)
        if value is None:
            continue
        if not isinstance(value, str):
            raise WorkflowBuilderError(f"{field} must be a string", status_code=400)
        if value.strip():
            if not _PRINTABLE_ASCII.fullmatch(value.strip()):
                # Never echo the value: it is a secret.
                raise WorkflowBuilderError(
                    f"{field} may only contain printable ASCII characters, without spaces",
                    status_code=400,
                )
            merged[field] = encrypt_value(value.strip())

    if server_values:
        merged.update(server_values)
    return merged


def redact_config(channel_type: str, config: dict[str, Any]) -> dict[str, Any]:
    """Return ``config`` with each secret replaced by ``<field>_set: bool``."""
    fields = _secret_fields(channel_type)
    redacted = {
        k: v
        for k, v in (config or {}).items()
        if k not in _ALL_SECRET_FIELDS and k not in _ALL_FLAGS
    }
    for field in fields:
        redacted[f"{field}_set"] = bool((config or {}).get(field))
    return redacted


def get_secret(channel: dict[str, Any], field: str) -> str:
    """Return the decrypted secret, or ``""`` if unset or not decryptable.

    A value that cannot be decrypted (for example after ``ENCRYPTION_KEY``
    changed) is logged by channel id and field name only.
    """
    stored = (channel.get("config") or {}).get(field)
    if not stored or not isinstance(stored, str):
        return ""
    try:
        return decrypt_value(stored)
    except Exception:
        logger.warning(
            "Cannot decrypt channel secret: channel=%s field=%s",
            channel.get("id"), field,
        )
        return ""


def scrub(text: str, *secrets: str) -> str:
    """Replace every secret in ``text`` with ``***``.

    One of fewer than 4 characters, such as "1", only as a whole word, or the text could not be read any more.
    ``mcp-runner/runner.py`` has the same rule.
    """
    patterns = [
        re.escape(secret) if len(secret) >= 4 else rf"(?<!\w){re.escape(secret)}(?!\w)"
        for secret in sorted(set(secrets), key=len, reverse=True) if secret.strip()
    ]
    return re.sub("|".join(patterns), "***", text) if patterns else text
