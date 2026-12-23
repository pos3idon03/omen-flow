"""The names and email addresses of people, for a reviewer who wants to reach who sent an approval."""

import asyncio
from itertools import batched

from pydantic import BaseModel

from app.dal import approval_dal
from app.features.auth import gateway_client
from app.utils.logger import get_logger

logger = get_logger(__name__)

MOST_SECONDS = 2  # for all questions to the gateway together: a list of approvals waits for them
_MOST_IDS = 200  # the gateway takes no more at once


class _Contact(BaseModel):
    id: str
    username: str
    email: str


class _Contacts(BaseModel):
    users: list[_Contact]


async def contacts_of(user_ids: list[str]) -> dict[str, tuple[str, str]]:
    """``(name, email)`` by user id. Either can be empty, and who is not known is left out.

    Never fails. Whom the gateway does not name is looked up among the members of the operational roles.
    """
    found: dict[str, tuple[str, str]] = {}
    try:
        async with asyncio.timeout(MOST_SECONDS):
            for some in batched(user_ids, _MOST_IDS):
                answer = await gateway_client.ask("POST", "users/contacts", json={"user_ids": some})
                found |= {user.id: (user.username, user.email) for user in _Contacts.model_validate_json(answer).users}
    except gateway_client.GatewayError as exc:
        logger.warning("Senders not looked up at the gateway: %s", exc)
    except (TimeoutError, ValueError) as exc:  # its text can hold addresses
        logger.warning("Senders not looked up at the gateway: error=%s", type(exc).__name__)
    try:
        return await approval_dal.get_member_contacts([each for each in user_ids if each not in found]) | found
    except Exception as exc:
        logger.warning("Senders not looked up among the members: error=%s", type(exc).__name__)
        return found
