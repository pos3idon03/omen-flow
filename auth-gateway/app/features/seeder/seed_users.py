"""Create dev users and assign platform roles."""

import logging

from app.dal import database, role_dal
from app.features.auth.credentials import create_account
from app.features.seeder.seed_data import get_dev_users

logger = logging.getLogger(__name__)


async def seed_dev_users() -> int:
    """Create every user returned by get_dev_users() and assign their platform role.

    Returns the number of users successfully seeded.
    """
    pool = await database.get_pool()
    seeded = 0

    for entry in get_dev_users():
        email, username = entry["email"], entry["username"]
        role = entry["platform_role"].value

        account = await create_account(email, username, entry["password"], or_existing=True)
        if account is None:
            logger.warning("Seed: cannot create or find user %s — skipping", email)
            continue
        async with pool.acquire() as conn:
            await role_dal.upsert_platform_role(conn, account.id, role)

        logger.info("Seeded dev user %s (%s) with role %s", username, account.email, role)
        seeded += 1

    return seeded
