"""Create dev users in Supabase and assign platform roles."""

import logging
from uuid import UUID

from supabase_auth.errors import AuthApiError

from app.dal import database, role_dal, user_dal
from app.features.seeder.seed_data import get_dev_users

logger = logging.getLogger(__name__)


async def seed_dev_users() -> int:
    """Create every user returned by get_dev_users() and assign their platform role.

    Returns the number of users successfully seeded.
    """
    sb = database.get_supabase()
    pool = await database.get_pool()
    seeded = 0

    for entry in get_dev_users():
        email = entry["email"]
        username = entry["username"]
        password = entry["password"]
        role = entry["platform_role"].value

        user_id = await _ensure_user(sb, pool, email, username, password)
        if user_id is None:
            continue

        async with pool.acquire() as conn:
            await role_dal.upsert_platform_role(conn, user_id, role)

        logger.info("Seeded dev user %s (%s) with role %s", username, email, role)
        seeded += 1

    return seeded


async def _ensure_user(sb, pool, email: str, username: str, password: str) -> UUID | None:
    """Create the Supabase auth user or return the existing one's id."""
    try:
        result = sb.auth.admin.create_user(
            {
                "email": email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {"username": username},
            }
        )
        if result.user is None:
            logger.warning("Seed: Supabase returned no user for %s", email)
            return None
        return UUID(str(result.user.id))
    except AuthApiError as exc:
        logger.debug("Seed: create_user for %s did not succeed (%s), looking up existing", email, exc.message)
        async with pool.acquire() as conn:
            existing = await user_dal.get_user_by_email(conn, email)
        if existing is None:
            logger.warning("Seed: cannot create or find user %s — skipping", email)
            return None
        return existing.id
