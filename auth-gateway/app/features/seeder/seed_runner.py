"""Orchestrates dev-environment seeding for auth-gateway.

Only runs when APP_ENV=dev and the database contains no users.
"""

import logging

from app.config import get_settings
from app.dal import database
from app.features.seeder.seed_users import seed_dev_users

logger = logging.getLogger(__name__)


async def _is_db_empty() -> bool:
    """Return True when ``auth.users`` has zero rows."""
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT COUNT(*)::int AS n FROM auth.users")
        return (row["n"] if row else 0) == 0


async def run_dev_seed() -> None:
    """Entry point called from the application lifespan."""
    settings = get_settings()

    if settings.app_env != "dev":
        logger.debug("Dev seed skipped: APP_ENV=%s (not 'dev')", settings.app_env)
        return

    if settings.auth_provider != "real":
        logger.debug("Dev seed skipped: AUTH_PROVIDER=%s (not 'real')", settings.auth_provider)
        return

    if not await _is_db_empty():
        logger.info("Dev seed skipped: database already contains users")
        return

    logger.info("APP_ENV=dev and database is empty — running dev seed")
    seeded = await seed_dev_users()
    logger.info("Dev seed complete: %d users created", seeded)
