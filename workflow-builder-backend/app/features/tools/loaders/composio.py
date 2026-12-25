"""The actions of a connected app as tools of an agent, with the account of whom the run acts for and no other."""

import asyncio
import functools
import json
from typing import Any

from langchain_core.tools import StructuredTool, ToolException

from app.dal import connected_apps_dal, tool_dal
from app.features.governance.audit_logger import record_app_action
from app.features.tools.connected_apps import added, composio
from app.features.tools.connected_apps.catalogue import ALWAYS, CONNECTED_APP, READS, WRITES, Action, App, app_of, is_connected_app
from app.utils.config import get_tool_timeout
from app.utils.errors import ToolNotConfiguredError
from app.utils.logger import get_logger
from app.utils.tool_outcome import MAY_BE_DONE, NOTHING_DONE

logger = get_logger(__name__)

NOT_CONNECTED = "Connect your account for {name} first: in the chat app, under Settings > Connected accounts."
_NOBODY = (
    "{name} works only with the account of whoever a run acts for, and here that is nobody, as in the test of a single step "
    "or with a shared bot. Use the chat with the agent."
)
_ENDED = "The access to your {name} account has ended. Connect it again: in the chat app, under Settings > Connected accounts."
_ADMIN = "Composio does not accept this installation at the moment, so {name} cannot be used. An admin must look at its account there."
_WAITS = (1.0, 3.0)  # before another try of an action that only reads, when there were too many


class NothingDoneError(ToolException):
    """Refused before the app has done anything."""


def _as_text(kind: str, error: ToolException) -> str:
    """For the agent, in the words by which ``tool_outcome`` knows what may have been done."""
    if isinstance(error, NothingDoneError):
        return f"Error: {NOTHING_DONE} {error}"
    return f"Error: {error}" if kind == READS else f"Error: {error} {MAY_BE_DONE}"


def refusing(tool: StructuredTool, why: str) -> StructuredTool:
    """The same tool for an agent, which only says why it does nothing."""
    async def refuse(**_: Any) -> str:
        raise NothingDoneError(why)

    return tool.model_copy(update={"coroutine": refuse})


async def load_connected_app(cfg: dict[str, Any], *, user_id: str) -> list[Any]:
    """``ToolNotConfiguredError`` when the app is off, or this person has no account connected to it.

    The saved row counts, not ``cfg``: that can be written into a workflow.
    """
    row, app = await _saved(str(cfg.get("id") or ""))
    await _connection(app, user_id)
    actions = [action for action in app.actions if action.slug in row["composio_actions"]]
    return [_tool(app, action, user_id) for action in actions]


async def _saved(tool_id: str) -> tuple[dict[str, Any], App]:
    row = await tool_dal.get_tool(tool_id) if is_connected_app(tool_id) and composio.available() else None
    if not row:
        raise ToolNotConfiguredError(f"{app.name if (app := app_of(tool_id)) else 'This app'} is not turned on.")
    return row, await added.app_of_row(row)


async def _connection(app: App, user_id: str) -> dict[str, Any]:
    if not user_id:
        raise ToolNotConfiguredError(_NOBODY.format(name=app.name))
    connection = await connected_apps_dal.connection_of(app.tool_id, user_id)
    if not connection or connection["status"] == "pending":
        raise ToolNotConfiguredError(NOT_CONNECTED.format(name=app.name))
    if connection["status"] != "active":
        raise ToolNotConfiguredError(_ENDED.format(name=app.name))
    return connection


def _tool(app: App, action: Action, user_id: str) -> StructuredTool:
    definition = app.definitions[action.slug]

    async def run(**arguments: Any) -> str:  # no partial: LangGraph reads the types of a function
        return await _run(app, action, user_id, arguments)

    return StructuredTool(
        name=action.name, description=definition["description"], args_schema=definition["input_schema"],
        coroutine=run,
        metadata={CONNECTED_APP: action.kind, "readOnlyHint": action.kind == READS},
        handle_tool_error=functools.partial(_as_text, action.kind),
    )


async def _run(app: App, action: Action, user_id: str, arguments: dict[str, Any]) -> str:
    """Do it, and write down that it was done, never with what."""
    outcome, log_id = "unknown", ""
    try:
        answer = await _answer(app, action, user_id, arguments)
        outcome, log_id = "success" if answer.get("successful") else "failed", str(answer.get("log_id") or "")
        if outcome == "failed":
            await _notice_end(app, user_id)
            said = composio.without_ids(str(answer.get("error") or "no reason given"))[:1000]
            raise ToolException(f"{app.name} did not do this: {said}")
        return json.dumps(answer.get("data"), ensure_ascii=False)
    except NothingDoneError:
        outcome = "refused"
        raise
    finally:
        await record_app_action(user_id, app.toolkit, action.slug, outcome, log_id)


async def _answer(app: App, action: Action, user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    known = app.definitions[action.slug]["input_schema"]["properties"]
    if unknown := sorted(set(arguments) - set(known)):  # such as another mailbox, which a reviewer may not notice
        raise NothingDoneError(f"{action.name} has no argument {', '.join(unknown)}.")
    try:  # again for each call: an agent can hold its tools for longer than the person wants it to
        row, now = await _saved(app.tool_id)
        connection = await _connection(app, user_id)
    except ToolNotConfiguredError as exc:
        raise NothingDoneError(str(exc)) from None
    saved = now.action(action.slug)
    if not saved or action.slug not in row["composio_actions"]:
        raise NothingDoneError(f"{action.name} was turned off.")
    if saved.kind != action.kind:  # it may have to ask somebody now, and this agent does not know that yet
        raise NothingDoneError(f"An admin has just changed what {action.name} is. Start again to use it.")

    waits = iter(_WAITS if action.kind == READS else ())
    while True:
        try:
            return await composio.execute(
                action.slug, app.version, user_id, connection["connected_account_id"], arguments,
                seconds=max(4.0, get_tool_timeout() - 5),
            )
        except composio.ComposioError as exc:
            if exc.status == 429 and (wait := next(waits, None)) is not None:
                await asyncio.sleep(wait)
                continue
            logger.warning("An action of an app failed: action=%s status=%s", action.slug, exc.status)
            raise await _explained(app, user_id, exc) from None


async def _explained(app: App, user_id: str, exc: composio.ComposioError) -> ToolException:
    """Why, for the agent and the person. Without a clear no it stays open whether the app has done it."""
    if exc.status is None or exc.status == 408 or exc.status >= 500:
        return ToolException(f"{app.name} gave no answer through Composio.")
    if exc.status in (401, 402):
        logger.error("Composio refuses this installation: status=%s said=%s", exc.status, exc.said)
        return NothingDoneError(_ADMIN.format(name=app.name))
    if exc.status == 429:
        return NothingDoneError(f"There were too many requests to {app.name}. Try again later.")
    if await _notice_end(app, user_id):
        return NothingDoneError(_ENDED.format(name=app.name))
    return NothingDoneError(f"{app.name} refused this: {exc.said or 'no reason given'}")


async def _notice_end(app: App, user_id: str) -> bool:
    """Whether the access has ended, such as when the person has taken it back at the app. Then it is remembered."""
    try:
        connection = await connected_apps_dal.connection_of(app.tool_id, user_id)
        if not connection or await composio.is_active(connection["connected_account_id"]):
            return False
        await connected_apps_dal.set_status(connection["id"], "expired")
        return True
    except Exception as exc:
        logger.warning("The access to an app was not checked: toolkit=%s error=%s", app.toolkit, type(exc).__name__)
        return False


def approval_marks(tools: list[Any] | None) -> dict[str, list[str]]:
    """Which of these tools ask a person before they run, by what they are and not by what a workflow says of them."""
    strictest = (None, READS, WRITES, ALWAYS)
    kinds: dict[str, str | None] = {}
    for tool in tools or []:  # of two with one name nobody knows here which of them an agent gets
        kinds[tool.name] = max(kinds.get(tool.name), (tool.metadata or {}).get(CONNECTED_APP), key=strictest.index)
    return {
        "asks_first": [name for name, kind in kinds.items() if kind and kind != READS],
        "always_asks": [name for name, kind in kinds.items() if kind == ALWAYS],
        "only_reads": [name for name, kind in kinds.items() if kind == READS],
    }
