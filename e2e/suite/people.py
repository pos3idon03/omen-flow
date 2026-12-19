"""The people who use the app in the tests."""

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from outside import has_rights
from stack import SETTINGS


@dataclass(frozen=True)
class Person:
    name: str
    role: str | None
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    password: str = ""
    workflows: tuple[str, ...] = ()  # those that a Viewer may start

    @property
    def access(self) -> list[dict[str, str]]:
        return [{"workflow_id": w, "access_level": "Executor"} for w in self.workflows]

    @property
    def email(self) -> str:
        return f"{self.name}@e2e.example"

    def token(self, valid_for: timedelta = timedelta(hours=1), signed_in: timedelta = timedelta()) -> str:
        """What the gateway gives this person, who signed in ``signed_in`` ago. Signing in itself: test_sign_in.py."""
        now = datetime.now(UTC)
        claims: dict[str, Any] = {
            "sub": self.id, "username": self.name, "email": self.email, "platform_role": self.role,
            "workflow_access": self.access,
            "display_name": "", "avatar_url": "", "auth_time": (now - signed_in).timestamp(),
            "iat": int((now + min(valid_for, timedelta())).timestamp()), "exp": int((now + valid_for).timestamp()),
        }
        return jwt.encode(claims, SETTINGS["JWT_SECRET"], algorithm="HS256")


def someone(role: str | None, *, workflows: tuple[str, ...] = ()) -> Person:
    """A new person, whom no other test knows."""
    person = Person(f"{(role or 'nobody').lower()}-{uuid.uuid4().hex[:8]}", role, workflows=workflows)
    has_rights(person)
    return person


# Those whom the gateway knows: they can sign in on screen, and own a bot
KNOWN = {
    u["username"]: Person(u["username"], u["platform_role"], u["id"], u["password"])
    for u in json.loads(SETTINGS["MOCK_USERS_JSON"])
}
