"""Load mock users from JSON env for AUTH_PROVIDER=mock."""

import json
import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid5

from app.config import get_settings

logger = logging.getLogger(__name__)

_NS = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


@dataclass
class MockUser:
    id: UUID
    username: str
    password: str
    email: str
    platform_role: str | None
    workflow_access: list[dict[str, Any]]


_mock_users_by_username: dict[str, MockUser] = {}
_mock_users_by_email: dict[str, MockUser] = {}


def load_mock_users() -> None:
    global _mock_users_by_username, _mock_users_by_email
    _mock_users_by_username = {}
    _mock_users_by_email = {}
    settings = get_settings()
    try:
        data = json.loads(settings.mock_users_json)
    except json.JSONDecodeError as e:
        logger.warning("Invalid MOCK_USERS_JSON: %s", e)
        return
    for entry in data:
        u = entry.get("username", "")
        if not u:
            continue
        uid = UUID(entry["id"]) if entry.get("id") else uuid5(_NS, u)
        wa = entry.get("workflow_access") or []
        mu = MockUser(
            id=uid,
            username=u,
            password=str(entry.get("password", "")),
            email=str(entry.get("email", f"{u}@mock.local")),
            platform_role=entry.get("platform_role"),
            workflow_access=wa,
        )
        _mock_users_by_username[u] = mu
        _mock_users_by_email[mu.email.lower()] = mu
    logger.info("Loaded %d mock users", len(_mock_users_by_username))


def get_mock_user(username: str) -> MockUser | None:
    return _mock_users_by_username.get(username)


def get_mock_user_by_id(user_id: UUID) -> MockUser | None:
    return next((user for user in _mock_users_by_username.values() if user.id == user_id), None)


def mock_authenticate(email: str, password: str) -> MockUser | None:
    """Authenticate by email (primary) or username (fallback)."""
    u = _mock_users_by_email.get(email.lower())
    if u is None:
        u = _mock_users_by_username.get(email)
    if not u or u.password != password:
        return None
    return u
