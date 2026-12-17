"""Create a bootstrap SuperAdmin when none exists (AUTH_PROVIDER=real only)."""

import logging

from app.config import get_settings
from app.dal import database
from app.dal import role_dal
from app.features.auth.credentials import create_account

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

    email = settings.seed_admin_email.strip().lower()  # the username is made from it
    username_display = email.split("@")[0] if "@" in email else email

    # Somebody with the address already gets the role and keeps their password
    account = await create_account(email, username_display, settings.seed_admin_password.strip(), or_existing=True)
    if account is None:
        logger.error("Seed admin: username %s is taken by another address; create the user manually", username_display)
        return

    async with pool.acquire() as conn:
        await role_dal.upsert_platform_role(conn, account.id, "SuperAdmin")
    logger.info("Seed admin: ensured SuperAdmin platform role for %s", account.email)
