"""What a person may do now who is not signed in here: the owner of a personal bot, or whoever queued a run.

The auth-gateway is asked, again for every decision. Its answer becomes an ``AuthContext``,
so a bot and the worker follow the same rule as the app.
"""

from typing import Any
from urllib.parse import quote

from pydantic import BaseModel

from app.features.auth import gateway_client
from app.features.auth.context import AuthContext
from app.features.auth.settings import enforce_auth
from app.utils.config import get_env
from app.utils.errors import RightsNotCheckedError, WorkflowNotAllowedError
from app.utils.logger import get_logger

logger = get_logger(__name__)


class _WorkflowRight(BaseModel):
    workflow_id: str
    access_level: str


class _Rights(BaseModel):
    platform_role: str | None
    workflow_access: list[_WorkflowRight]


async def of_channel(channel: dict[str, Any]) -> AuthContext:
    """What a message to this bot may start. Nobody's rights limit a shared bot.

    ``RightsNotCheckedError`` when the gateway gives no clear answer.
    """
    if channel.get("user_id") is None:
        return AuthContext(unrestricted=True)
    if not enforce_auth():
        return AuthContext.dev_unrestricted()
    return await _ask_gateway(str(channel["user_id"]))


async def _ask_gateway(user_id: str) -> AuthContext:
    try:
        answer = await gateway_client.ask("GET", f"users/{quote(user_id, safe='')}/rights")
        rights = _Rights.model_validate_json(answer)
    except gateway_client.GatewayError as exc:
        logger.error("Rights not checked: %s", exc)
        raise RightsNotCheckedError() from None
    except ValueError as exc:
        logger.error("Rights not checked: error=%s", type(exc).__name__)
        raise RightsNotCheckedError() from None
    return AuthContext.from_claims({"sub": user_id, **rights.model_dump()})


async def ensure_may_still_run(
    user_id: str | None, target_type: str, target_id: str, may_use_all: bool | None,
) -> AuthContext | None:
    """Refuse a run whose person has lost the right to it while it was queued. Raises a ``ConversationRefusedError``.

    Returns what the gateway says of the person now, or None when it was not asked.

    ``may_use_all`` is what the route knew of their access to every agent: it is used when the gateway cannot be
    asked, as it has no key here. Then only the grants for agents are looked up again, because those for workflows
    are known to the gateway alone. None is of a job from before this check.
    """
    from app.features.agents.agent_access_manager import ensure_may_use

    if not user_id or may_use_all is None or not enforce_auth():
        return None
    can_ask = bool(get_env("AUTH_SERVICE_KEY").strip())
    ctx = await _ask_gateway(user_id) if can_ask else AuthContext(unrestricted=may_use_all, user_id=user_id)
    if target_type == "agent":
        await ensure_may_use([target_id], ctx)
    elif can_ask and not ctx.can_run_workflow(target_id):
        raise WorkflowNotAllowedError()
    return ctx if can_ask else None
