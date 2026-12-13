"""Create a bootstrap SuperAdmin when none exists (AUTH_PROVIDER=real only)."""

import logging
from uuid import UUID

from supabase_auth.errors import AuthApiError

from app.config import get_settings
from app.dal import database
from app.dal import role_dal
from app.dal import user_dal

logger = logging.getLogger(__name__)


async def seed_initial_admin_if_needed() -> None:
    settings = get_settings()
    if settings.auth_provider != "real":
        return

    pool = await database.get_pool()
    async with pool.acquire() as conn:
        # Not for an Admin: without a SuperAdmin nobody could ever appoint one
        if await role_dal.count_super_admins(conn) > 0:
            logger.info("Seed admin skipped: a SuperAdmin already exists")
            return

    if not settings.seed_admin_password.strip():
        logger.warning(
            "No SuperAdmin in platform roles; set SEED_ADMIN_PASSWORD to create "
            "a bootstrap admin on startup (see SEED_ADMIN_EMAIL)."
        )
        return

    email = settings.seed_admin_email.strip().lower()
    password = settings.seed_admin_password.strip()
    username_display = email.split("@")[0] if "@" in email else email

    sb = database.get_supabase()
    user_id: UUID | None = None

    try:
        result = sb.auth.admin.create_user(
            {
                "email": email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {"username": username_display},
            }
        )
        if result.user is None:
            logger.error("Seed admin: Supabase create_user returned no user")
            return
        user_id = UUID(str(result.user.id))
    except AuthApiError as exc:
        logger.info(
            "Seed admin: Supabase create_user did not succeed (%s); using existing user if present",
            exc.message,
        )
        async with pool.acquire() as conn:
            existing = await user_dal.get_user_by_email(conn, email)
        if existing is None:
            logger.error(
                "Seed admin: no user for %s and create failed; fix credentials or create the user manually",
                email,
            )
            return
        user_id = existing.id

    async with pool.acquire() as conn:
        await role_dal.upsert_platform_role(conn, user_id, "SuperAdmin")
    logger.info("Seed admin: ensured SuperAdmin platform role for %s", email)
