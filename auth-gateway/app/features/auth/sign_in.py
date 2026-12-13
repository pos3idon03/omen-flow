"""How long a sign-in lasts, and the token of somebody who is signed in.

A sign-in begins when the password is checked (``auth_time`` in the token) and ends after ``JWT_EXPIRE_DAYS``, however
often its token is renewed. It ends earlier when the password, the second factor or the role changes, or when the person
is deleted: ``sign_ins.valid_from`` moves, and those from before it no longer count.

The backend trusts a token without asking here, so a token itself lasts only ``ACCESS_TOKEN_MINUTES``. The apps get a new
one from ``/auth/me``, also for a token that has run out.
"""

from datetime import datetime
from uuid import UUID

import asyncpg

from app.dal import role_dal, sign_in_dal, user_dal
from app.dtos.auth_dto import TokenUser
from app.features.auth.user_token import token_user_from_parts
from app.utils import jwt_tokens

ENDED = "Your sign-in has ended. Please sign in again."


class SignInEndedError(Exception):
    """Somebody has to sign in again."""


def require_valid(state: dict | None, auth_time: float) -> dict:
    """The state of a person (``sign_in_dal.get_state``) whose sign-in of this moment still counts."""
    if state is None or (state["valid_from"] and auth_time < state["valid_from"].timestamp()):
        raise SignInEndedError(ENDED)
    return state


async def issue(conn: asyncpg.Connection, user_id: UUID, auth_time: float) -> tuple[str, TokenUser]:
    """A token with the present rights, for a sign-in that began at ``auth_time``."""
    role = require_valid(await sign_in_dal.get_state(conn, user_id), auth_time)["role"]
    user = await user_dal.get_user_by_id(conn, user_id)
    if not user:
        raise SignInEndedError(ENDED)
    person = token_user_from_parts(
        user_id=user.id, username=user.username, email=user.email, platform_role=role,
        workflow_rows=await role_dal.list_workflow_access_for_user(conn, user_id),
        display_name=user.display_name, avatar_url=user.avatar_url,
    )
    return jwt_tokens.issue_for(person, auth_time), person


async def end_others(conn: asyncpg.Connection, user_id: UUID) -> str:
    """End every sign-in of somebody who changed something themselves. Returns the token for the device they did it on.

    A new sign-in and no exception for the old one: whoever copied its token is signed out too.
    """
    began: datetime = await sign_in_dal.end_all(conn, user_id)
    return (await issue(conn, user_id, began.timestamp()))[0]
