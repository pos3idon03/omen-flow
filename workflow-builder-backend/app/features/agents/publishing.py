"""Changes of an agent that nobody's run uses until they are published.

``config`` of an agent is always what runs use. For an agent with ``needs_approval`` a saved change goes to its
``draft``, and becomes the agent when a person who did not write any of it approves it. A draft that is there
stays one when approval is no longer needed; then whoever may change the agent may publish it.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.dal import agent_dal
from app.features.agents.config_checks import check_agent_config
from app.features.auth.context import AuthContext
from app.features.versioning import version_service
from app.features.versioning.secrets import with_secrets_of, without_secrets
from app.features.versioning.serializers import readable_diff, serialize_agent
from app.utils.errors import DraftChangedError, WorkflowBuilderError

DRAFT, WAITING, SENT_BACK = "draft", "waiting", "sent_back"
_PUBLISHED = ("name", "description", "config")


async def save(row: dict[str, Any], updates: dict[str, Any], ctx: AuthContext, summary: str = "") -> dict[str, Any]:
    """Change an agent, or its draft. Returns its new row."""
    await check_agent_config(updates.get("config") or {})
    draft = row.get("draft")
    if not (draft or row.get("needs_approval")):
        return await _write_live(row, updates, ctx.author, summary)
    rest = {key: value for key, value in updates.items() if key not in _PUBLISHED}
    live, before = _published(row), _published(draft or row)
    after = {**before, **{key: updates[key] for key in _PUBLISHED if key in updates}}
    if after == live:
        rest |= {"draft": None, "draft_revision": None}
    elif after != before:
        me = str(ctx.user_id)
        rest |= {"draft_revision": uuid.uuid4().hex, "draft": {
            **after, "state": DRAFT, "editors": sorted({*(draft or {}).get("editors", []), me}),
            "changed_by": ctx.author, "changed_at": datetime.now(UTC).isoformat(),
            "note": "", "note_by": None,
        }}
    if not rest:
        return row
    return _still_there(await agent_dal.change_draft(str(row["id"]), rest))


async def restore(row: dict[str, Any], updates: dict[str, Any], ctx: AuthContext, summary: str) -> dict[str, Any]:
    """As ``save``, for an old version. It does not replace what somebody is working on."""
    if row.get("draft"):
        raise WorkflowBuilderError(
            "This agent has a draft. Publish or discard it before you bring back a version.", status_code=409,
        )
    return await save(row, updates, ctx, summary)


def details(row: dict[str, Any], ctx: AuthContext) -> dict[str, Any]:
    """The draft, how it differs from what runs use, and why the caller may not publish it, if so."""
    draft = _draft_of(row)
    live, new = row.get("config") or {}, draft["config"]
    return {
        **{key: draft[key] for key in (*_PUBLISHED, "state", "changed_by", "changed_at", "note", "note_by")},
        "revision": row["draft_revision"],
        "diff": readable_diff(json.loads(serialize_agent(row)), json.loads(serialize_agent(draft)), "published", "draft"),
        "keys_changed": with_secrets_of(live, without_secrets(new)) != new,
        "not_publishable": _why_not(row, draft, ctx),
    }


async def ask(row: dict[str, Any], note: str, ctx: AuthContext) -> dict[str, Any]:
    draft = _draft_of(row)
    await check_agent_config(draft["config"])  # nobody should look at what cannot be published
    return await _tell(row, draft, WAITING, note, ctx)


async def send_back(row: dict[str, Any], revision: str, note: str, ctx: AuthContext) -> dict[str, Any]:
    draft = _draft_of(row, revision)
    if draft["state"] != WAITING:
        raise WorkflowBuilderError("This draft does not wait for approval.", status_code=409)
    return await _tell(row, draft, SENT_BACK, note, ctx)


async def publish(row: dict[str, Any], revision: str, ctx: AuthContext) -> dict[str, Any]:
    """Make the draft the agent. ``revision`` is the one that the caller has seen."""
    draft = _draft_of(row, revision)
    if why := _why_not(row, draft, ctx):
        raise WorkflowBuilderError(why, status_code=403 if draft["state"] == WAITING else 409)
    await check_agent_config(draft["config"])
    new = await agent_dal.change_draft(
        str(row["id"]), {**_published(draft), "draft": None, "draft_revision": None, "updated_at": "now()"}, revision,
    )
    if not new:
        raise DraftChangedError()
    approved = f"Approved by {ctx.author}" if row.get("needs_approval") else ""
    await version_service.record(version_service.ENTITY_AGENT, new, draft["changed_by"], row, approved)
    return new


async def discard(row: dict[str, Any], revision: str) -> dict[str, Any]:
    _draft_of(row, revision)
    new = await agent_dal.change_draft(str(row["id"]), {"draft": None, "draft_revision": None}, revision)
    if not new:
        raise DraftChangedError()
    return new


async def set_needs_approval(row: dict[str, Any], needed: bool, ctx: AuthContext) -> dict[str, Any]:
    """Who builds may ask for more control, and only an Admin for less: otherwise anybody could go around it."""
    if not needed and row.get("needs_approval") and not ctx.can_manage_roles():
        raise WorkflowBuilderError("Only an Admin can let changes of this agent take effect without approval.", status_code=403)
    return _still_there(await agent_dal.change_draft(str(row["id"]), {"needs_approval": needed}))


async def _write_live(row: dict[str, Any], updates: dict[str, Any], author: str | None, summary: str) -> dict[str, Any]:
    new = _still_there(await agent_dal.update_agent(str(row["id"]), updates))
    await version_service.record(version_service.ENTITY_AGENT, new, author, row, summary)
    return new


async def _tell(row: dict[str, Any], draft: dict[str, Any], state: str, note: str, ctx: AuthContext) -> dict[str, Any]:
    told = {**draft, "state": state, "note": note.strip(), "note_by": ctx.author}
    new = await agent_dal.change_draft(str(row["id"]), {"draft": told}, row["draft_revision"])
    if not new:
        raise DraftChangedError()
    return new


def _why_not(row: dict[str, Any], draft: dict[str, Any], ctx: AuthContext) -> str | None:
    if not row.get("needs_approval"):
        return None
    if draft["state"] != WAITING:
        return "Approval has not been asked for yet."
    if not ctx.unrestricted and str(ctx.user_id) in draft["editors"]:
        return "You changed this draft, so another person must approve it."
    return None


def _draft_of(row: dict[str, Any], revision: str | None = None) -> dict[str, Any]:
    draft = row.get("draft")
    if not draft:
        raise WorkflowBuilderError("This agent has no draft. It was published or discarded.", status_code=404)
    if revision is not None and revision != row["draft_revision"]:
        raise DraftChangedError()
    return draft


def _published(source: dict[str, Any]) -> dict[str, Any]:
    return {"name": source.get("name") or "", "description": source.get("description") or "", "config": source.get("config") or {}}


def _still_there(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        raise WorkflowBuilderError("Agent not found", status_code=404)
    return row
