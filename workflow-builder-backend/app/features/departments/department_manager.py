"""Business logic for department management."""

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from app.dal import department_dal
from app.utils.errors import DepartmentNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def create_department(
    name: str,
    description: str = "",
    color: str = "#4A90D9",
    icon: str = "",
) -> dict[str, Any]:
    data = {
        "id": str(uuid.uuid4()),
        "name": name,
        "description": description,
        "color": color,
        "icon": icon,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return await department_dal.create_department(data)


async def list_departments() -> list[dict[str, Any]]:
    return await department_dal.list_departments()


async def get_department(department_id: str) -> dict[str, Any]:
    row = await department_dal.get_department(department_id)
    if not row:
        raise DepartmentNotFoundError(department_id)
    return row


async def update_department(
    department_id: str,
    updates: dict[str, Any],
) -> dict[str, Any]:
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    row = await department_dal.update_department(department_id, updates)
    if not row:
        raise DepartmentNotFoundError(department_id)
    return row


async def delete_department(department_id: str) -> None:
    deleted = await department_dal.delete_department(department_id)
    if not deleted:
        raise DepartmentNotFoundError(department_id)
