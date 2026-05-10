"""Create dev operational (approval) roles in the database."""

import uuid

from app.dal import operational_role_dal
from app.features.seeder.seed_data import DEV_OPERATIONAL_ROLES
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def seed_dev_operational_roles() -> int:
    """Create every role in DEV_OPERATIONAL_ROLES that doesn't already exist.

    Returns the number of roles successfully seeded.
    """
    existing = await operational_role_dal.list_roles()
    existing_names = {r["name"] for r in existing}
    seeded = 0

    for entry in DEV_OPERATIONAL_ROLES:
        if entry["name"] in existing_names:
            logger.debug("Operational role '%s' already exists, skipping", entry["name"])
            continue

        data = {
            "id": str(uuid.uuid4()),
            "name": entry["name"],
            "description": entry["description"],
        }
        await operational_role_dal.create_role(data)
        logger.info("Seeded operational role '%s'", entry["name"])
        seeded += 1

    return seeded
