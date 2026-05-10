"""Seed data definitions for the dev environment.

These users and roles are ONLY created when APP_ENV=dev and the database is
empty.  Never used in production.
"""

import os

from app.models.roles import PlatformRoleType

_FALLBACK_PASSWORDS: dict[str, str] = {
    "superadmin": "DevSuperAdmin123!",
    "admin": "DevAdmin123!",
    "builder": "DevBuilder123!",
    "viewer": "DevViewer123!",
}


def _seed_password(role: str) -> str:
    env_key = f"DEV_{role.upper()}_PASSWORD"
    return os.environ.get(env_key, _FALLBACK_PASSWORDS[role])


def get_dev_users() -> list[dict]:
    """Return seed users, reading passwords from env vars when available.

    Environment variables checked (falling back to built-in defaults):
      DEV_SUPERADMIN_PASSWORD, DEV_ADMIN_PASSWORD,
      DEV_BUILDER_PASSWORD, DEV_VIEWER_PASSWORD
    """
    app_env = os.environ.get("APP_ENV", "").lower()
    if app_env not in ("dev", "development", "test"):
        raise RuntimeError(
            "Seed data must not be used outside dev/test environments "
            f"(APP_ENV={app_env!r})"
        )

    return [
        {
            "email": "superadmin@dev.local",
            "username": "superadmin",
            "password": _seed_password("superadmin"),
            "platform_role": PlatformRoleType.SuperAdmin,
        },
        {
            "email": "admin@dev.local",
            "username": "admin",
            "password": _seed_password("admin"),
            "platform_role": PlatformRoleType.Admin,
        },
        {
            "email": "builder@dev.local",
            "username": "builder",
            "password": _seed_password("builder"),
            "platform_role": PlatformRoleType.Builder,
        },
        {
            "email": "viewer@dev.local",
            "username": "viewer",
            "password": _seed_password("viewer"),
            "platform_role": PlatformRoleType.Viewer,
        },
    ]
