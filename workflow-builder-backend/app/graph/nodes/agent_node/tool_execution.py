"""Tool execution, guard lookup/data, and failure escalation."""

import asyncio
import json
import time
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import ToolMessage
from pydantic import ValidationError

from app.features.claims.check import add_to_material, seconds_for
from app.features.claims.corrections import why_not_usable
from app.features.governance.audit_logger import record_policy_decision, record_tool_invocation
from app.features.governance.governance_service import evaluate_action as _governance_eval
from app.features.observability import activity_manager
from app.features.tools.connected_apps.catalogue import own_account
from app.features.tools.web_tools import limited_to
from app.features.workflow.live_status import tell, tell_tool
from app.features.workflow.pause_gate import DEFAULT_CHANNEL
from app.utils.logger import get_logger
from app.utils.tool_classifier import READ_ONLY_TOOLS
from app.utils.tool_outcome import (
    MAY_BE_DONE,
    ONLY_READS,
    OUTCOME,
    OWN_FILES,
    changes_outside,
    clearly_refused,
    gives_a_link,
    is_an_error,
    keeps_to_own_files,
    only_reads,
    unknown_tool_answer,
)

from . import begun_actions
from .reviewed_calls import arguments_digest, not_run, refuse
from .schema_utils import GuardApprovalRequired, get_required_params

logger = get_logger(__name__)

_PERMANENT_TOOL_FAILURE_THRESHOLD = 3
ASK_IN_THE_CHAT = {"enabled": True, "notification_channel": "chat"}


def build_guard_lookup(
    skill_approval_configs: dict[str, dict[str, Any]],
    tool_name_to_skill_id: dict[str, str],
    tool_metadata: list[dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Build a tool-name -> approval config lookup for guard mode.

    Each call of a name in it needs a reviewer: every tool of a guarded skill,
    except ``READ_ONLY_TOOLS`` from their own built-in source. ``tool_metadata``
    says where a name comes from. Without it, or when any other skill provides
    the same name, it needs a reviewer. Of several skills with the same name
    one guard is enough; the settings of the skill whose tool is used come first.

    A connected app says itself which of its tools need an approval (``asks_first``). They have one also when nothing was
    chosen for the app, and those that ``always_asks`` also when somebody has turned it off.
    """
    apps = [skill for skill in tool_metadata or [] if skill.get("asks_first")]
    if not skill_approval_configs and not apps:
        return {}

    sources: dict[str, set[str]] = {}
    for skill in tool_metadata or []:
        for name in skill.get("tool_names") or []:
            sources.setdefault(name, set()).add(skill.get("source_tool") or "")
    only_read = {
        name for name, found in sources.items()
        if all(name in READ_ONLY_TOOLS.get(source, ()) for source in found)
    }
    # Nothing else may provide the name: it could be the tool that is used.
    only_read |= {
        name for skill in tool_metadata or [] for name in skill.get("only_reads") or []
        if sum(name in (other.get("tool_names") or []) for other in tool_metadata or []) == 1
    }
    provided = [
        *tool_name_to_skill_id.items(),
        *((name, skill["tool_id"]) for skill in tool_metadata or [] for name in skill.get("tool_names") or []),
    ]
    lookup: dict[str, dict[str, Any]] = {}
    for tool_name, skill_id in provided:
        cfg = skill_approval_configs.get(skill_id)
        if cfg and isinstance(cfg, dict) and cfg.get("enabled") and tool_name not in only_read:
            lookup.setdefault(tool_name, cfg)
    for app in apps:
        turned_off = (skill_approval_configs.get(app["tool_id"]) or {}).get("enabled") is False
        for tool_name in app["always_asks"] if turned_off else app["asks_first"]:
            lookup.setdefault(tool_name, ASK_IN_THE_CHAT)
    return lookup


def build_guard_data(
    tool_name: str,
    tool_args: dict[str, Any],
    node_name: str,
    guard_cfg: dict[str, Any],
    call_id: str = "",
) -> dict[str, Any]:
    """What a reviewer is asked about one tool call, and which call that is.

    ``tool_call_id`` and ``args_digest`` are compared again before the tool runs
    (see ``reviewed_calls``): the arguments shown may be shortened or masked.
    """
    from app.features.approvals.approval_formatter import (
        MAX_ARGUMENT_IN_MESSAGE,
        Hidden,
        clip_for_review,
        format_guard_metadata,
        format_guard_title,
        get_tool_display_name,
        mask_secrets,
    )
    from app.features.workflow.pause_gate import guard_channel

    channel = guard_channel(guard_cfg.get("notification_channel"))
    channel_config: dict[str, str] = {}
    if channel == "slack":
        for key in ("slack_channel_id", "slack_bot_id"):
            val = guard_cfg.get(key)
            if val:
                channel_config[key] = val

    display_name = get_tool_display_name(tool_name)
    hidden = Hidden()
    guard_data: dict[str, Any] = {
        "prompt": format_guard_title(node_name, tool_name),
        "node": node_name,
        "type": "guard",
        "tool_name": tool_name,
        "tool_call_id": call_id,
        "args_digest": arguments_digest(tool_args),
        "tool_args": {k: clip_for_review(str(v)) for k, v in tool_args.items()},
        # Masked before it is turned into text and cut, while names can still be told apart.
        "slack_tool_args": {
            k: clip_for_review(
                v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str), MAX_ARGUMENT_IN_MESSAGE,
            )
            for k, v in mask_secrets(tool_args, hidden).items()
        },
        "notification_channel": channel,
        "agent_name": node_name,
        "tool_display_name": display_name,
        "approval_metadata": format_guard_metadata(node_name, tool_name, tool_args),
        **channel_config,
    }
    if hidden.names:
        guard_data["hidden_args"] = asdict(hidden)
    op_role_id = guard_cfg.get("operational_role_id")
    if op_role_id:
        guard_data["operational_role_id"] = op_role_id
    logger.info("Guard approval required for tool '%s' on agent '%s'", tool_name, node_name)
    return guard_data


def check_tool_failure_escalation(
    tool_results: list[ToolMessage],
    permanent_failure_counts: dict[str, int],
    node_name: str,
) -> dict[str, Any] | None:
    """Check tool results for permanent failures and escalate if threshold reached.

    Updates *permanent_failure_counts* in-place.  Returns interrupt data
    for the first tool that exceeded ``_PERMANENT_TOOL_FAILURE_THRESHOLD``,
    or ``None`` if no escalation is needed.
    """
    from app.features.approvals.approval_formatter import clip_for_review

    for msg in tool_results:
        tool_name = getattr(msg, "name", "") or ""
        extra = getattr(msg, "additional_kwargs", {}) or {}
        if extra.get("is_permanent"):
            permanent_failure_counts[tool_name] = permanent_failure_counts.get(tool_name, 0) + 1
        else:
            permanent_failure_counts.pop(tool_name, None)

    for tool_name, count in permanent_failure_counts.items():
        if count >= _PERMANENT_TOOL_FAILURE_THRESHOLD:
            error_content = ""
            for msg in tool_results:
                if getattr(msg, "name", "") == tool_name:
                    error_content = getattr(msg, "content", "")
                    break
            category = ""
            for msg in tool_results:
                extra = getattr(msg, "additional_kwargs", {}) or {}
                if getattr(msg, "name", "") == tool_name and extra.get("error_category"):
                    category = extra["error_category"]
                    break
            logger.warning(
                "Agent '%s' tool '%s' hit permanent failure threshold (%d), requesting recovery",
                node_name, tool_name, count,
            )
            return {
                "prompt": (
                    f"Tool '{tool_name}' has failed {count} times with a permanent error "
                    f"({category or 'unknown'}). Please provide guidance: fix the issue, "
                    f"skip this tool, or suggest an alternative approach.\n"
                    f"Error: {clip_for_review(str(error_content), 500)}"
                ),
                "node": node_name,
                "type": "tool_failure",
                "tool_name": tool_name,
                "error_category": category,
                "notification_channel": DEFAULT_CHANNEL,
            }
    return None


async def execute_single_tool(
    call: dict[str, Any],
    tool_map: dict[str, Any],
    node_name: str,
    activity_context: dict[str, Any] | None = None,
    *,
    tool_timeout: int | None = None,
    max_tool_result_chars: int | None = None,
    governed_identity: Any | None = None,
) -> ToolMessage:
    """Execute a single tool call with timeout and result validation."""
    from app.utils.config import (
        get_max_tool_result_chars,
        get_tool_timeout,
    )
    from app.utils.tool_error_classifier import classify_tool_error

    tool_name = call.get("name", "")
    tool_args = call.get("args", {})
    tool_call_id = call.get("id", "")
    tool_timeout = seconds_for(tool_name, tool_timeout if tool_timeout is not None else get_tool_timeout())
    max_result_chars = max_tool_result_chars if max_tool_result_chars is not None else get_max_tool_result_chars()

    tool = tool_map.get(tool_name)
    if tool is None:
        logger.warning("Agent '%s' called unknown tool '%s'", node_name, tool_name)
        return unknown_tool_answer(call, tool_map)
    if why := why_not_usable(tool_name, tool_args):
        return not_run(call, why)

    schema = getattr(tool, "args_schema", None)
    if schema and not tool_args:
        required = get_required_params(schema)
        if required:
            logger.warning(
                "Agent '%s' called tool '%s' with empty arguments; required: %s",
                node_name, tool_name, required,
            )
            params_desc = ", ".join(
                f"{name} ({info.get('type', 'string')}): {info.get('description', 'no description')}"
                for name, info in required.items()
            )
            return not_run(call, (
                f"tool '{tool_name}' was called with empty arguments. "
                f"You MUST provide ALL required parameters.\n"
                f"Required parameters:\n{params_desc}\n"
                f"Call the tool again with the correct arguments."
            ))

    _gov_agent_id = node_name
    if governed_identity is not None:
        _gov_agent_id = getattr(governed_identity, "agent_id", node_name)
        _caps = list(getattr(governed_identity, "capabilities", ()))
        allowed, reason = await _governance_eval(
            tool_name, tool_args, _gov_agent_id, capabilities=_caps,
        )
        await record_policy_decision(
            tool_name, _gov_agent_id, allowed, reason,
        )
        if not allowed:
            logger.warning(
                "Governance DENIED tool '%s' for agent '%s': %s",
                tool_name, node_name, reason,
            )
            return not_run(call, f"tool '{tool_name}' denied by governance policy — {reason}", not_allowed=True)

    own_files = {OWN_FILES: True} if keeps_to_own_files(tool) else {}
    reads = {ONLY_READS: [tool_name]} if only_reads(tool) else {}
    changes = changes_outside(tool_name)
    tool_started_at = datetime.now(UTC)
    t0 = time.monotonic()
    tell_tool(tool_name)
    try:
        logger.info("Agent '%s' executing tool '%s'", node_name, tool_name)
        if activity_context:
            await activity_manager.log_event(
                workflow_id=activity_context.get("workflow_id"),
                workflow_name=activity_context.get("workflow_name", ""),
                thread_id=activity_context.get("thread_id", ""),
                source="tool",
                event_type="tool_called",
                actor_name=node_name,
                node_name=activity_context.get("node_name", node_name),
                node_type="agent",
                started_at=tool_started_at,
            )

        if changes:
            await begun_actions.begin(tool_name)
        with limited_to(tool_timeout, max_result_chars):
            result = await asyncio.wait_for(tool.ainvoke(tool_args), timeout=tool_timeout)
        elapsed = time.monotonic() - t0
        content = result if isinstance(result, str) else str(result)

        if not content.strip():
            content = f"Tool '{tool_name}' returned empty result. Try different parameters or a different tool."
        elif len(content) > max_result_chars:
            content = content[:max_result_chars] + f"\n...[truncated from {len(content)} chars]"

        logger.info(
            "Agent '%s' tool '%s' completed in %.1fs",
            node_name, tool_name, elapsed,
        )
        from app.utils.tool_usage_memory import record_success as _record_tool_success
        _record_tool_success(node_name, tool_name, tool_args)
        await record_tool_invocation(
            tool_name, tool_args, _gov_agent_id, "success",
        )
        if activity_context:
            await activity_manager.log_event(
                workflow_id=activity_context.get("workflow_id"),
                workflow_name=activity_context.get("workflow_name", ""),
                thread_id=activity_context.get("thread_id", ""),
                source="tool",
                event_type="tool_completed",
                actor_name=node_name,
                node_name=activity_context.get("node_name", node_name),
                node_type="agent",
                started_at=tool_started_at,
                finished_at=datetime.now(UTC),
            )
        marks = {OUTCOME: "nothing" if clearly_refused(content) else "unknown", **own_files, **reads} if is_an_error(content) else reads
        message = ToolMessage(content=content, tool_call_id=tool_call_id, name=tool_name, additional_kwargs=marks)
        add_to_material([message])
        return message

    except asyncio.TimeoutError:
        err_content = f"Error: tool '{tool_name}' timed out after {tool_timeout}s"
        if changes and not own_files:
            err_content = f"{err_content}. {MAY_BE_DONE}"
        logger.error("Agent '%s' tool '%s' timed out after %ds", node_name, tool_name, tool_timeout)
        if activity_context:
            await activity_manager.log_event(
                workflow_id=activity_context.get("workflow_id"),
                workflow_name=activity_context.get("workflow_name", ""),
                thread_id=activity_context.get("thread_id", ""),
                source="tool",
                event_type="tool_failed",
                actor_name=node_name,
                node_name=activity_context.get("node_name", node_name),
                node_type="agent",
                started_at=tool_started_at,
                finished_at=datetime.now(UTC),
            )
        return ToolMessage(
            content=err_content, tool_call_id=tool_call_id, name=tool_name, additional_kwargs={OUTCOME: "unknown", **own_files, **reads},
        )

    except Exception as e:
        err_info = classify_tool_error(e)
        # LangChain checks the arguments against the schema before the tool begins.
        refused = clearly_refused(e) or (isinstance(e, ValidationError) and e.title == getattr(schema, "__name__", None))
        may_be_done = changes and not own_files and not refused
        hint = MAY_BE_DONE if may_be_done else err_info["retry_hint"]
        err_content = f"Error executing '{tool_name}': {e}\n[{err_info['category']}] {hint}"
        logger.error("Agent '%s' tool '%s' failed: %s", node_name, tool_name, type(e).__name__)
        if activity_context:
            await activity_manager.log_event(
                workflow_id=activity_context.get("workflow_id"),
                workflow_name=activity_context.get("workflow_name", ""),
                thread_id=activity_context.get("thread_id", ""),
                source="tool",
                event_type="tool_failed",
                actor_name=node_name,
                node_name=activity_context.get("node_name", node_name),
                node_type="agent",
                started_at=tool_started_at,
                finished_at=datetime.now(UTC),
            )
        return ToolMessage(
            content=err_content,
            tool_call_id=tool_call_id,
            name=tool_name,
            additional_kwargs={
                "error_category": err_info["category"],
                # Else the recovery would ask for the same call with better arguments.
                "is_permanent": bool(err_info.get("is_permanent", False)) and not may_be_done,
                OUTCOME: "nothing" if refused else "unknown",
                **own_files,
                **reads,
            },
        )


async def execute_tool_calls(
    tool_calls: list[dict[str, Any]],
    tool_map: dict[str, Any],
    node_name: str,
    *,
    guard_configs: dict[str, dict[str, Any]] | None = None,
    can_wait: bool = True,
    activity_context: dict[str, Any] | None = None,
    tool_timeout: int | None = None,
    max_tool_result_chars: int | None = None,
    parallel_tool_calls: bool = True,
    governed_identity: Any | None = None,
) -> list[ToolMessage]:
    """Invoke requested tools and return ``ToolMessage`` results.

    Tools execute in parallel (default) or sequentially when
    ``parallel_tool_calls`` is ``False``. Tools that need a reviewer do not: when there
    are any, the others run and ``GuardApprovalRequired`` is raised. With
    ``can_wait`` False nobody can be asked, so guarded calls are refused.

    A tool that is not in ``tool_map`` never waits: it would run later with more tools than these. A call that waits
    without a question keeps the names of these ``tools``, as it is looked at again before it runs.
    """
    guard_configs = guard_configs or {}
    known = [call.get("name", "") in tool_map for call in tool_calls]
    guarded = [  # nobody is asked about corrections that cannot be used, as they never run
        is_known and call["name"] in guard_configs and not why_not_usable(call["name"], call.get("args") or {})
        for call, is_known in zip(tool_calls, known)
    ]
    if any(guarded):
        # One after the other means that what follows a guarded call waits for it too.
        first = len(tool_calls) if parallel_tool_calls or not can_wait else guarded.index(True)
        ready = [c for i, c in enumerate(tool_calls) if not known[i] or (not guarded[i] and i < first)]
        results = await execute_tool_calls(
            ready, tool_map, node_name,
            activity_context=activity_context, tool_timeout=tool_timeout,
            max_tool_result_chars=max_tool_result_chars, parallel_tool_calls=parallel_tool_calls,
            governed_identity=governed_identity,
        )
        if not can_wait:
            return [*results, *(refuse(c) for c, g in zip(tool_calls, guarded) if g)]
        waiting: list[dict[str, Any]] = []
        for i, call in enumerate(tool_calls):
            if guarded[i]:
                ask = build_guard_data(
                    call["name"], call.get("args") or {}, node_name, guard_configs[call["name"]],
                    call.get("id") or "",
                ) | own_account(tool_map[call["name"]])
                waiting.append({"ask": ask, "call": call})
                if activity_context:
                    await activity_manager.log_event(
                        workflow_id=activity_context.get("workflow_id"),
                        workflow_name=activity_context.get("workflow_name", ""),
                        thread_id=activity_context.get("thread_id", ""),
                        source="tool",
                        event_type="guard_requested",
                        actor_name=node_name,
                        node_name=activity_context.get("node_name", node_name),
                        node_type="agent",
                    )
            elif known[i] and i >= first:
                waiting.append({"ask": None, "call": call, "tools": sorted(tool_map)})
        raise GuardApprovalRequired(waiting, results)

    tool_kwargs: dict[str, Any] = {}
    if tool_timeout is not None:
        tool_kwargs["tool_timeout"] = tool_timeout
    if max_tool_result_chars is not None:
        tool_kwargs["max_tool_result_chars"] = max_tool_result_chars
    if governed_identity is not None:
        tool_kwargs["governed_identity"] = governed_identity

    if parallel_tool_calls:
        # A link comes after the rest of the turn: another call of it may be making the file.
        turns = [[i for i, call in enumerate(tool_calls) if gives_a_link(call.get("name")) is last] for last in (False, True)]
        found: dict[int, Any] = {}
        for turn in turns:
            tasks = [execute_single_tool(tool_calls[i], tool_map, node_name, activity_context, **tool_kwargs) for i in turn]
            found |= zip(turn, await asyncio.gather(*tasks, return_exceptions=True))
        results = [found[i] for i in range(len(tool_calls))]
    else:
        results: list[ToolMessage | Exception] = []
        for call in tool_calls:
            try:
                result = await execute_single_tool(call, tool_map, node_name, activity_context, **tool_kwargs)
                results.append(result)
            except Exception as exc:
                results.append(exc)

    tool_messages: list[ToolMessage] = []
    for idx, result in enumerate(results):
        if isinstance(result, ToolMessage):
            tool_messages.append(result)
        elif isinstance(result, Exception):
            call = tool_calls[idx]
            tool_messages.append(ToolMessage(
                content=f"Error executing tool '{call.get('name', '')}': {result}",
                tool_call_id=call.get("id", ""),
                name=call.get("name", ""),
            ))
        else:
            call = tool_calls[idx]
            tool_messages.append(ToolMessage(
                content=str(result),
                tool_call_id=call.get("id", ""),
                name=call.get("name", ""),
            ))

    tell("thinking")
    return tool_messages
