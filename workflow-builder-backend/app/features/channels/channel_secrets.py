"""Encrypt, hide and read the secrets stored in ``trigger_channels.config``.

Secret fields are stored as Fernet ciphertext. They are never returned by the
API (``redact_config``) and never logged: callers that build URLs from a
secret must catch transport errors and log only the exception type, or run the
text through ``scrub``.
"""

from typing import Any

from app.utils.encryption import decrypt_value, encrypt_value
from app.utils.logger import get_logger

logger = get_logger(__name__)

SECRET_FIELDS: dict[str, tuple[str, ...]] = {
    "telegram": ("bot_token",),
    "slack": ("bot_token", "signing_secret"),
}

# Channel types with no entry above still never store a known secret name in
# plaintext: they are treated as having every known secret field.
_ALL_SECRET_FIELDS: tuple[str, ...] = tuple(
    dict.fromkeys(f for fields in SECRET_FIELDS.values() for f in fields)
)


def _secret_fields(channel_type: str) -> tuple[str, ...]:
    return SECRET_FIELDS.get(channel_type, _ALL_SECRET_FIELDS)


def merge_config(
    channel_type: str, stored: dict[str, Any], incoming: dict[str, Any],
) -> dict[str, Any]:
    """Return the config to persist after a client create or edit.

    - A secret in ``incoming`` that is a non-blank string is encrypted and
      replaces the stored one. A missing, blank or non-string value keeps the
      stored ciphertext. Stored values are never encrypted a second time.
    - ``<field>_set`` keys from the client are ignored and never stored.
    - Other incoming keys replace the stored ones with the same name.
    - Stored non-secret keys missing from ``incoming`` are kept, so values
      written by the server (bot_user_id, team_id, ...) survive a client edit.
      The consequence is that a client cannot delete a non-secret key by
      omitting it.
    """
    fields = _secret_fields(channel_type)
    flags = {f"{f}_set" for f in fields}

    merged = {k: v for k, v in (stored or {}).items() if k not in flags}
    for key, value in (incoming or {}).items():
        if key in flags or key in fields:
            continue
        merged[key] = value

    for field in fields:
        value = (incoming or {}).get(field)
        if isinstance(value, str) and value.strip() and value != merged.get(field):
            merged[field] = encrypt_value(value.strip())
    return merged


def redact_config(channel_type: str, config: dict[str, Any]) -> dict[str, Any]:
    """Return ``config`` with each secret replaced by ``<field>_set: bool``."""
    fields = _secret_fields(channel_type)
    flags = {f"{f}_set" for f in fields}
    redacted = {
        k: v for k, v in (config or {}).items() if k not in fields and k not in flags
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
    """Replace every non-empty secret in ``text`` with ``***``."""
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, "***")
    return text
