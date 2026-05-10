"""Orchestrates dev-environment seeding for workflow-builder-backend.

Only runs when APP_ENV=dev and the operational_roles table is empty.
"""

import os

from app.dal import operational_role_dal
from app.features.seeder.seed_operational_roles import seed_dev_operational_roles
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def _is_roles_table_empty() -> bool:
    """Return True when the operational_roles table has zero rows."""
    existing = await operational_role_dal.list_roles()
    return len(existing) == 0


async def run_dev_seed() -> None:
    """Entry point called from the application lifespan."""
    app_env = os.getenv("APP_ENV", "production").lower()

    if app_env != "dev":
        logger.debug("Dev seed skipped: APP_ENV=%s (not 'dev')", app_env)
        return

    if not await _is_roles_table_empty():
        logger.info("Dev seed skipped: operational_roles table already has data")
        return

    logger.info("APP_ENV=dev and operational_roles table is empty — running dev seed")
    seeded = await seed_dev_operational_roles()
    logger.info("Dev seed complete: %d operational roles created", seeded)
