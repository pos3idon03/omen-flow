"""Validate OAuth redirect origins against an allowlist to prevent open-redirect attacks."""

import os
from urllib.parse import urlparse

from app.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_ORIGIN = "http://localhost:3000"

_ALLOWED_ORIGINS: frozenset[str] | None = None


def _get_allowed_origins() -> frozenset[str]:
    global _ALLOWED_ORIGINS
    if _ALLOWED_ORIGINS is None:
        raw = os.environ.get("ALLOWED_ORIGINS", "")
        origins = {o.strip().rstrip("/") for o in raw.split(",") if o.strip()}
        origins.add(_DEFAULT_ORIGIN)
        _ALLOWED_ORIGINS = frozenset(origins)
    return _ALLOWED_ORIGINS


def validate_redirect_origin(origin: str) -> str:
    """Return *origin* if it belongs to the allowlist, otherwise the default.

    Strips trailing slashes before comparison.  Only scheme+host+port are
    checked — path components are ignored.
    """
    if not origin:
        return _DEFAULT_ORIGIN

    cleaned = origin.strip().rstrip("/")
    parsed = urlparse(cleaned)

    if parsed.scheme not in ("http", "https"):
        logger.warning("Blocked redirect to non-HTTP origin: %s", cleaned)
        return _DEFAULT_ORIGIN

    normalised = f"{parsed.scheme}://{parsed.netloc}"

    if normalised in _get_allowed_origins():
        return normalised

    logger.warning("Blocked redirect to untrusted origin: %s", cleaned)
    return _DEFAULT_ORIGIN
