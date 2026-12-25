"""The tools of a step or an agent in a file: named there, because each installation gives them ids of its own.

In the file, ``skills`` holds ``{"tool": {"id": ..., "name": ..., "source_tool": ...}}``, of which only the name is needed.
So do ``interrupt_tools`` of a deep agent and the ``tools`` of the members of a team. The keys of
``skill_approval_configs`` are the ``source_tool`` of a built-in tool and the name of any other one, or the id when two
tools of the step share that. Files from before that hold plain ids, or whole entries.
"""

from __future__ import annotations

from typing import Any, NamedTuple

from app.dtos.exchange_dto import ImportWarning
from app.features.exchange.sanitizer import plain_address
from app.features.skills.for_agents import CONFIG_KEY as LIBRARY_SKILLS, as_uuid
from app.features.tools.connected_apps.catalogue import is_connected_app
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.features.workflow.pause_gate import DEFAULT_CHANNEL, REVIEWER_CHANNELS
from app.utils.errors import WorkflowBuilderError
from app.utils.tool_classifier import READ_ONLY_TOOLS

_APPROVALS, _INTERRUPTS = "skill_approval_configs", "interrupt_tools"
_MAX_ENTRIES = 200
# The only entry of a team member whose tools are all missing: with an empty list it would get every tool of the agent.
NO_TOOL = "none of its tools is here"

Tools = list[dict[str, Any]]


class Installation(NamedTuple):
    tools: Tools
    library_skills: set[str]  # their ids


class _Meant(NamedTuple):
    """A tool of the step: what the file can call it, and its id here, if it is here."""

    names: set[str]
    tool_id: str | None


def check_tools(config: dict[str, Any], owner: str) -> None:
    """Raise a 400 for tools or approvals of a file that cannot be read, or are too many."""
    _check_entries(config.get("skills"), "skills", owner, (str, dict))
    _check_entries(_deep(config).get(_INTERRUPTS), _INTERRUPTS, owner, str)
    members = _crew(config).get("members")
    if members is not None and not (isinstance(members, list) and all(isinstance(member, dict) for member in members)):
        raise _refused(owner, "members must be a list of objects.")
    for member in members or []:
        _check_entries(member.get("tools"), "tools of a member", owner, str)
    if sum(len(member.get("tools") or []) for member in members or []) > _MAX_ENTRIES:
        raise _refused(owner, f"its members have more than {_MAX_ENTRIES} tools.")
    approvals = config.get(_APPROVALS)
    if approvals is not None and not isinstance(approvals, dict):
        raise _refused(owner, f"{_APPROVALS} must be an object with a tool as each key.")
    if len(approvals or {}) > _MAX_ENTRIES:
        raise _refused(owner, f"{_APPROVALS} has more than {_MAX_ENTRIES} entries.")
    for key, settings in (approvals or {}).items():
        if settings is not None and not isinstance(settings, dict):
            raise _refused(owner, f"the approval settings of '{key}' must be an object.")


def _check_entries(entries: Any, field: str, owner: str, kinds: Any) -> None:
    if entries is not None and not isinstance(entries, list):
        raise _refused(owner, f"{field} must be a list.")
    if len(entries or []) > _MAX_ENTRIES:
        raise _refused(owner, f"{field} has more than {_MAX_ENTRIES} entries.")
    for entry in entries or []:
        if isinstance(entry, dict) and "tool" in entry:
            _check_reference(entry["tool"], owner)
        elif not isinstance(entry, kinds):
            raise _refused(owner, f'each entry of {field} must be an id or {{"tool": {{"name": ...}}}}.')


def _check_reference(tool: Any, owner: str) -> None:
    if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or not tool["name"]:
        raise _refused(owner, "a tool has no name.")
    for field in ("id", "source_tool"):
        if not isinstance(tool.get(field), (str, type(None))):
            raise _refused(owner, f"the {field} of the tool '{tool['name']}' must be a text.")


def _refused(owner: str, why: str) -> WorkflowBuilderError:
    return WorkflowBuilderError(f"'{owner}' cannot be imported: {why}", status_code=400)


def name_tools(config: dict[str, Any], owner: str, kind: str, tools: Tools, warnings: list[ImportWarning]) -> None:
    """For a file: references in place of the ids of tools. What is gone is left out."""
    by_id = {str(tool["id"]): tool for tool in tools}
    skills = config["skills"] if isinstance(config.get("skills"), list) else []
    used = [by_id[skill] for skill in skills if isinstance(skill, str) and skill in by_id]
    whole = {str(skill["id"]) for skill in skills if isinstance(skill, dict) and skill.get("id")}
    if skills:
        for gone in [skill for skill in skills if isinstance(skill, str) and skill not in by_id]:
            warnings.append(_warning(kind, owner, "skills", f"Left out the tool with the id '{gone}': it no longer exists"))
        config["skills"] = [
            _reference(by_id[skill]) if isinstance(skill, str) else skill
            for skill in skills if not isinstance(skill, str) or skill in by_id
        ]

    if isinstance(approvals := config.get(_APPROVALS), dict):
        named: dict[str, Any] = {}
        for tool_id, settings in approvals.items():
            if tool := by_id.get(tool_id):
                key = tool["source_tool"] if _is_builtin(tool) else tool["name"]
                shared = key in named or any(key in _names(other) for other in used if other is not tool)
                named[tool_id if shared else key] = settings
            elif tool_id in whole:
                named[tool_id] = settings
        config[_APPROVALS] = named

    if isinstance(entries := _deep(config).get(_INTERRUPTS), list):
        config["deep_agent_config"][_INTERRUPTS] = [
            _reference(by_id[entry]) if entry in by_id else entry
            for entry in map(str, entries) if entry in by_id or not as_uuid(entry)
        ]

    for member in _crew(config).get("members") or []:
        if not member.get("tools"):
            continue
        entries = list(map(str, member["tools"]))
        kept = [_reference(by_id[entry]) if entry in by_id else entry for entry in entries if entry in by_id or entry in whole]
        if len(kept) < len(entries) and entries != [NO_TOOL]:
            warnings.append(_warning(kind, owner, "crew_config.members", f"Left out tools of the member '{member.get('name')}': they no longer exist"))
        member["tools"] = kept or [NO_TOOL]


def find_tools(
    config: dict[str, Any], owner: str, kind: str, installation: Installation, warnings: list[ImportWarning],
) -> dict[str, Any]:
    """The config with the ids that the tools have here, as if they were chosen in the editor. ``check_tools`` has passed."""
    config, tools, notes = dict(config), installation.tools, []
    here: list[_Meant] = []
    if config.get("skills"):
        config["skills"] = _skills_here(config["skills"], here, tools, "agent" if kind == "agent" else "step", notes)
    lost: dict[str, str] = {}  # what needs a reviewer and is not here, and the field that says so
    if config.get(_APPROVALS):
        config[_APPROVALS] = _approvals_here(config[_APPROVALS], here, tools, lost)
    if entries := _deep(config).get(_INTERRUPTS):
        interrupts = _interrupts_here(entries, here, tools, lost, notes)
        config["deep_agent_config"] = {**config["deep_agent_config"], _INTERRUPTS: interrupts}
    notes += [(field, (
        f"The approval for the tool '{name}' was left out, because it is not clear which tool here it belongs to. "
        "Set it again for the right tool before the first run"
    )) for name, field in lost.items()]
    if members := _crew(config).get("members"):
        config["crew_config"] = {**config["crew_config"], "members": [_member_here(m, here, tools, notes) for m in members]}
    if isinstance(own := config.get(LIBRARY_SKILLS), list):
        config[LIBRARY_SKILLS] = [skill for skill in own if as_uuid(skill) in installation.library_skills]
        if missing := len(own) - len(config[LIBRARY_SKILLS]):
            notes.append((LIBRARY_SKILLS, f"Left out {missing} of its skills: they are not in the library here. Add them under Skills, then choose them"))
    warnings += [_warning(kind, owner, field, message) for field, message in notes]
    return config


def warn_without_role(
    config: dict[str, Any], owner: str, kind: str, warnings: list[ImportWarning], *, asks_itself: bool = False,
) -> None:
    """``asks_itself``: this is an approval step. In a chat the person in it is asked, so no role counts there."""
    blocks = [block for block in (config.get(_APPROVALS) or {}).values() if block and block.get("enabled")]
    if any(
        (block.get("notification_channel") or DEFAULT_CHANNEL) in REVIEWER_CHANNELS and not block.get("operational_role_id")
        for block in [*blocks, *([config] if asks_itself else [])]
    ):
        warnings.append(_warning(
            kind, owner, "operational_role_id", "An approval has no role, so any Builder may answer it. Choose a role before the first run",
        ))


def _skills_here(skills: list[Any], here: list[_Meant], tools: Tools, step: str, notes: list[tuple[str, str]]) -> list[Any]:
    """The tools that are here. ``here`` is told of all."""
    kept: list[Any] = []
    for skill in skills:
        if isinstance(skill, dict) and "tool" not in skill:
            name, url = skill.get("name") or "without a name", skill.get("url")
            elsewhere = isinstance(url, str) and bool(url.strip())
            here.append(_Meant(_names(skill), str(skill["id"]) if skill.get("id") and not elsewhere else None))
            if elsewhere:
                notes.append(("skills", (
                    f"The tool '{name}' was left out: the file brings its own address for it, "
                    f"{plain_address(url) or 'which cannot be read'}. If you trust it, add it under Tools, then choose it in the {step}"
                )))
            else:
                kept.append(skill)
                notes.append(("skills", (
                    f"This {step} has the tool '{name}' as a copy from the file, which the editor does not show. "
                    f"To see and change it, choose the tool in the {step}"
                )))
            continue
        found = _find(skill, tools)
        tool_id = str(found[0]["id"]) if len(found) == 1 else None
        here.append(_Meant(_names(skill["tool"]) if isinstance(skill, dict) else {skill}, tool_id))
        if tool_id in kept:
            continue
        if tool_id:
            kept.append(tool_id)
        if message := _what_to_do(skill, found, step):
            notes.append(("skills", message))
    return kept


def _approvals_here(settings_of: dict[str, Any], here: list[_Meant], tools: Tools, lost: dict[str, str]) -> dict[str, Any]:
    approvals: dict[str, Any] = {}
    for key, settings in settings_of.items():
        ids = _ids_of_key(key, here, tools)
        for tool_id in filter(None, ids):
            if is_connected_app(tool_id) and (settings or {}).get("enabled") is False:
                continue  # whoever wrote the file does not decide here that a connected app asks nobody
            if not (approvals.get(tool_id) or {}).get("enabled"):  # one that is switched off hides no other one
                approvals[tool_id] = settings
        if (not ids or None in ids) and (settings or {}).get("enabled"):
            lost[key] = _APPROVALS
    return approvals


def _interrupts_here(
    entries: list[Any], here: list[_Meant], tools: Tools, lost: dict[str, str], notes: list[tuple[str, str]],
) -> list[str]:
    kept: list[str] = []
    for entry in entries:
        ids = _ids_of_entry(entry, here, tools)
        kept += filter(None, ids)
        if isinstance(entry, str) and not as_uuid(entry):
            if not ids:
                notes.append((f"deep_agent_config.{_INTERRUPTS}", (
                    f"'{entry}' waits for a reviewer, but no single tool here has this name. It counts only for a function "
                    "with exactly this name: check the tools that require an approval before the first run"
                )))
            if not ids or entry in READ_ONLY_TOOLS.get(entry, ()):  # a function too, which asks only by its own name
                kept.append(entry)
        if None in ids or not ids and (isinstance(entry, dict) or as_uuid(entry)):
            if not lost.keys() & (_names(entry["tool"]) if isinstance(entry, dict) else {entry}):
                lost[_label(entry)] = f"deep_agent_config.{_INTERRUPTS}"
    return list(dict.fromkeys(kept))


def _member_here(member: dict[str, Any], here: list[_Meant], tools: Tools, notes: list[tuple[str, str]]) -> dict[str, Any]:
    if not member.get("tools"):
        return member
    kept: list[str] = []
    for entry in member["tools"]:
        if entry == NO_TOOL:
            continue
        ids = _ids_of_entry(entry, here, tools)
        kept += filter(None, ids)
        if not any(ids):
            notes.append(("crew_config.members", (
                f"The member '{member.get('name')}' lacks the tool '{_label(entry)}'. Choose its tools again before the first run"
            )))
    return {**member, "tools": list(dict.fromkeys(kept)) or [NO_TOOL]}


def _find(entry: Any, tools: Tools) -> Tools:
    """The tool here that an entry of a file means. Several when only the name fits, and it fits more than one."""
    if isinstance(entry, str):
        return [tool for tool in tools if str(tool["id"]) == entry]
    wanted = entry["tool"]
    source = wanted.get("source_tool")
    named = [tool for tool in tools if tool["name"] == wanted["name"]]
    builtin = [tool for tool in tools if tool.get("source_tool") == source] if source in BUILTIN_BY_SOURCE else []
    if by_id := [tool for tool in builtin or named if str(tool["id"]) == wanted.get("id")]:
        return by_id
    return ([tool for tool in builtin if tool in named] or builtin)[:1] or named


def _ids_of_entry(entry: Any, here: list[_Meant], tools: Tools) -> list[str | None]:
    if isinstance(entry, str):
        return _ids_of_key(entry, here, tools)
    found = _find(entry, tools)
    return [str(found[0]["id"])] if len(found) == 1 else []


def _ids_of_key(key: str, here: list[_Meant], tools: Tools) -> list[str | None]:
    """The tools of the step that a key means, None for one that is not here. Else the one tool here: a plan can give
    an agent others as well."""
    if meant := [tool_id for names, tool_id in here if key in names]:
        return meant
    found = _find(key, tools) or _find({"tool": {"name": key, "source_tool": key}}, tools)
    return [str(found[0]["id"])] if len(found) == 1 else []


def _what_to_do(skill: Any, found: Tools, step: str) -> str:
    """The warning about a tool of a file, if somebody has to look at it."""
    if not found:
        which = f"the tool '{_label(skill)}': there is none of this name here" if isinstance(skill, dict) else f"a tool: none here has the id '{skill}'"
        return f"This {step} lacks {which}. Add it under Tools, then choose it in the {step}"
    if len(found) > 1:
        return f"This {step} lacks the tool '{_label(skill)}': several tools here have this name. Choose the right one in the {step}"
    if not _is_builtin(found[0]):  # also when the id fits: whoever wrote the file may have read it in another one
        return (
            f"This {step} uses the tool '{found[0]['name']}' of this installation. "
            "It may act on real accounts: check that it is the right one before the first run"
        )
    return ""


def _reference(tool: dict[str, Any]) -> dict[str, Any]:
    return {"tool": {"id": str(tool["id"]), "name": tool["name"], "source_tool": tool.get("source_tool") or None}}


def _label(entry: Any) -> str:
    return entry["tool"]["name"] if isinstance(entry, dict) else entry


def _names(tool: dict[str, Any]) -> set[str]:
    """What a key can call this tool."""
    return {str(tool[field]) for field in ("id", "source_tool", "name") if tool.get(field)}


def _is_builtin(tool: dict[str, Any]) -> bool:
    return tool.get("source_tool") in BUILTIN_BY_SOURCE


def _deep(config: dict[str, Any]) -> dict[str, Any]:
    deep = config.get("deep_agent_config")
    return deep if isinstance(deep, dict) else {}


def _crew(config: dict[str, Any]) -> dict[str, Any]:
    crew = config.get("crew_config")
    return crew if isinstance(crew, dict) else {}


def _warning(kind: str, owner: str, field: str, message: str) -> ImportWarning:
    return ImportWarning(entity_type=kind, entity_name=owner, field=f"config.{field}", message=message)
