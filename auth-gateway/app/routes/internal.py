"""For the backend only, which has a key of its own for it. Without ``AUTH_SERVICE_KEY`` nothing here exists.

Not under ``/auth`` or ``/admin``: the frontends pass those on to the internet.
"""

import logging
import secrets
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from limits import parse

from app.config import get_settings
from app.dal import database, role_dal, user_dal
from app.dtos.rights_dto import UserRights, WorkflowRight
from app.features.auth.mock_users import get_mock_user_by_id
from app.utils.rate_limit import limiter, visitor

logger = logging.getLogger(__name__)

_WRONG_KEYS = parse("10/minute")


async def require_service_key(request: Request, x_service_key: Annotated[str, Header()] = "") -> None:
    """Only wrong keys count for the limit. After too many of them no key of that visitor is looked at."""
    counted_for = ("internal", visitor(request))
    if not limiter.limiter.test(_WRONG_KEYS, *counted_for):
        raise HTTPException(status_code=429, detail="Too many wrong keys")
    if not secrets.compare_digest(x_service_key.encode(), get_settings().auth_service_key.encode()):
        limiter.limiter.hit(_WRONG_KEYS, *counted_for)
        logger.warning("Wrong or missing service key from %s", counted_for[1])
        raise HTTPException(status_code=403, detail="Not allowed")


router = APIRouter(prefix="/internal", include_in_schema=False, dependencies=[Depends(require_service_key)])


@router.get("/users/{user_id}/rights", response_model=UserRights)
async def user_rights(user_id: str) -> UserRights:
    """The platform role and the workflow access of this user, read now. 404 for an unknown user.

    The backend asks for the owner of a personal bot. One that is not known (any more) may start nothing.
    """
    try:
        known_as = UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Unknown user") from None
    if get_settings().auth_provider == "mock":
        user = get_mock_user_by_id(known_as)
        if not user:
            raise HTTPException(status_code=404, detail="Unknown user")
        return _rights(user.platform_role, user.workflow_access)
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        if not await user_dal.get_user_by_id(conn, known_as):
            raise HTTPException(status_code=404, detail="Unknown user")
        return _rights(
            await role_dal.get_platform_role_for_user(conn, known_as),
            await role_dal.list_workflow_access_for_user(conn, known_as),
        )


def _rights(platform_role: str | None, access: list[dict]) -> UserRights:
    return UserRights(
        platform_role=platform_role,
        workflow_access=[
            WorkflowRight(workflow_id=str(row["workflow_id"]), access_level=str(row["access_level"])) for row in access
        ],
    )
