"""Whom a workflow or agent conversation and its runs belong to, and the rule that follows.

A conversation belongs to the person who started it. Only they and administrators
may read, continue, answer, stop or delete it. For everybody else it does not exist:
they get the same answer as for an id that nobody ever used. Reviewers do not come
through here, they answer an approval.

The owner is a user id, or ``NOBODY``: then only administrators may. That is so for
the runs of shared bots and of schedules.

- A thread is claimed before anything starts on it (``claim``, ``record``), and the
  table lets only the first one write. ``requester_user_id`` in the state of an older
  thread says who its run acted for.
- A plan has the owner of its conversation, which ``deep_agent_conversations`` stores.
- A run has the owner of its conversation, kept in Redis with its events
  (``run_event_stream.set_run_owner``). The run that follows an approval begins long
  after its id is known, so that one is found through the approval.
"""

import re
import uuid

from app.dal import agent_chat_dal, approval_dal, conversation_owner_dal, deep_agent_conversation_dal
from app.features.auth.context import AuthContext
from app.features.workflow import pause_gate
from app.features.workflow.checkpoint_pool import is_store_down
from app.features.workflow.run_event_stream import begun_thread, queued_on, run_owner
from app.utils.errors import ConversationNotFoundError, OwnerUnknownError, RunNotFoundError

NOBODY = ""
PLAN_THREAD = "deep-agent-exec-"  # + the id of the conversation
_RECORDS = ("documents-", "begun-", "plan-run-", "plan-pause-")  # threads on which the app keeps notes of its own
_SCHEDULED = re.compile(r"thread_[0-9a-f]{32}")  # the runs of users have shorter ids
BOT_THREAD = "-bot-"  # in the id of the conversation of a sender with a bot, which no client may begin


def _may_use(owner: str | None, ctx: AuthContext) -> bool:
    return ctx.can_manage_roles() or (bool(owner) and owner == ctx.user_id)


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------


async def owner_of(thread_id: str) -> str | None:
    """The owner of this thread. None when nothing was ever started on it."""
    if thread_id.startswith(PLAN_THREAD):
        return await _owner_of_plan(thread_id.removeprefix(PLAN_THREAD))
    if thread_id.startswith(_RECORDS):
        return None
    row = await conversation_owner_dal.get_owner(thread_id)
    if row:
        return row["user_id"] or NOBODY
    owner = await _owner_from_before(thread_id)
    if owner is not None:
        await record(thread_id, owner)
    return owner


async def _owner_from_before(thread_id: str) -> str | None:
    """The owner of a thread from before owners were stored."""
    if await is_store_down():
        raise OwnerUnknownError()
    if state := await pause_gate.state_of(thread_id):
        return NOBODY if _SCHEDULED.fullmatch(thread_id) else state.get("requester_user_id") or NOBODY
    return NOBODY if await agent_chat_dal.has_messages(thread_id) else None


async def _owner_of_plan(conversation_id: str) -> str | None:
    row = await deep_agent_conversation_dal.get_owner(conversation_id)
    return (row["user_id"] or NOBODY) if row else None


async def record(thread_id: str, user_id: str | None) -> None:
    """Store whom a thread belongs to that the app starts itself."""
    await conversation_owner_dal.claim(thread_id, user_id or None)


async def claim(thread_id: str, ctx: AuthContext) -> str:
    """Make the caller the owner of a thread that has none. Returns the owner, whom an administrator does not replace.

    Nothing may start when this raises. ``ConversationNotFoundError`` when the thread is somebody else's.
    """
    if thread_id.startswith((PLAN_THREAD, *_RECORDS)) or BOT_THREAD in thread_id:
        raise ConversationNotFoundError()
    if await owner_of(thread_id) is None:
        await record(thread_id, ctx.user_id)
    return await require(thread_id, ctx)


async def require(thread_id: str, ctx: AuthContext) -> str:
    """The owner of a conversation that the caller may use. ``ConversationNotFoundError`` when they may not."""
    owner = await owner_of(thread_id)
    if not _may_use(owner, ctx):
        raise ConversationNotFoundError()
    return owner or NOBODY


async def require_plan(conversation_id: str, ctx: AuthContext) -> str:
    """``require`` for the conversation of a plan. It must exist, also for an administrator."""
    owner = await _owner_of_plan(conversation_id)
    if owner is None or not _may_use(owner, ctx):
        raise ConversationNotFoundError()
    return owner


async def only_usable(thread_ids: list[str], ctx: AuthContext) -> set[str]:
    """Those of these threads that the caller may use."""
    if ctx.can_manage_roles():
        return set(thread_ids)
    owners = await conversation_owner_dal.get_owners(thread_ids)
    for thread_id in set(thread_ids) - set(owners):
        owners[thread_id] = await owner_of(thread_id)
    return {thread_id for thread_id, owner in owners.items() if _may_use(owner, ctx)}


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


async def _owner_of_run(run_id: str) -> str | None:
    """None when nothing says it, as for a run that has expired."""
    owner = await run_owner(run_id)
    if owner is not None:
        return owner
    try:
        approval = await approval_dal.get_approval(str(uuid.UUID(run_id)))
    except ValueError:  # not the run of an approval
        return None
    return await owner_of(approval["thread_id"]) if approval else None


async def may_follow_run(run_id: str, ctx: AuthContext) -> bool:
    """Whether the caller may read this run. False: nobody knows whose it is, so it is to look like an expired one.

    ``RunNotFoundError`` when it is somebody else's.
    """
    owner = await _owner_of_run(run_id)
    if _may_use(owner, ctx):
        return True
    if owner is not None:
        raise RunNotFoundError()
    return False


async def require_run(run_id: str, ctx: AuthContext) -> None:
    """``RunNotFoundError`` unless the caller may stop this run. Its thread says it when its own record is gone."""
    if await may_follow_run(run_id, ctx):
        return
    thread_id = await begun_thread(run_id) or (await queued_on(run_id))[0]
    if not thread_id or not _may_use(await owner_of(thread_id), ctx):
        raise RunNotFoundError()
