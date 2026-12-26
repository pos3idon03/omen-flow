"""Serializers that extract versionable content from DB rows.

Only content fields are included in versioned snapshots. Metadata
(id, timestamps, source) and security-sensitive fields (api_key, url,
command, args, env, headers)
are deliberately excluded.
"""

import difflib
import json
from typing import Any

from app.features.versioning.secrets import without_secrets

_PROMPT_FIELDS = (
    "name",
    "description",
    "role",
    "context",
    "task",
    "constraints",
    "structure",
    "examples",
)

_TOOL_FIELDS = (
    "name",
    "description",
    "instructions",
)


def serialize_prompt(row: dict[str, Any]) -> str:
    """Extract versionable prompt fields and return pretty-printed JSON."""
    snapshot = {k: row.get(k, "") for k in _PROMPT_FIELDS}
    return json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"


def serialize_tool(row: dict[str, Any]) -> str:
    """Extract versionable tool fields and return pretty-printed JSON."""
    snapshot = {k: row.get(k, "") for k in _TOOL_FIELDS}
    return json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"


def serialize_agent(row: dict[str, Any]) -> str:
    """The texts and the whole config of an agent, without keys."""
    snapshot = {
        "name": row.get("name") or "", "description": row.get("description") or "",
        "config": without_secrets(row.get("config") or {}),
    }
    return json.dumps(snapshot, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def serialize_skill(row: dict[str, Any]) -> str:
    """The whole package of a skill, so that a restore brings back its other files too."""
    snapshot = {
        "name": row["name"], "description": row["description"], "body": row["body"],
        "header": row.get("header") or {}, "files": row.get("files") or {},
    }
    return json.dumps(snapshot, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def changed_parts(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """What differs between two snapshots, in words. The parts of a config are named one by one."""
    before, after = ({**{k: v for k, v in s.items() if k != "config"}, **s.get("config", {})} for s in (before, after))
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    return sorted({"prompt" if k.startswith("prompt_") else k.replace("_", " ") for k in changed})


def readable_diff(
    old: dict[str, Any], new: dict[str, Any], old_name: str = "this version", new_name: str = "current",
) -> str:
    """A unified diff in which each line of a text is a line. In JSON a whole text is one."""
    return "\n".join(difflib.unified_diff(_lines(old), _lines(new), old_name, new_name, lineterm=""))


def _lines(value: Any, indent: str = "") -> list[str]:
    lines: list[str] = []
    entries = value.items() if isinstance(value, dict) else (("-", v) for v in value)
    for key, v in entries:
        label = f"{indent}{key}" if key == "-" else f"{indent}{key}:"
        if isinstance(v, (dict, list)) and v:
            lines += [label, *_lines(v, indent + "  ")]
        elif isinstance(v, str) and "\n" in v:
            lines += [label, *(f"{indent}  {line}" for line in v.split("\n"))]
        else:
            lines.append(f"{label} {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}")
    return lines


def deserialize_snapshot(raw: str) -> dict[str, Any]:
    """Parse a JSON snapshot string back into a dict."""
    return json.loads(raw)


def tool_texts(snapshot: dict[str, Any]) -> dict[str, Any]:
    """What a restore may write to a tool: its texts, never how it is reached or with which secrets."""
    return {k: snapshot[k] for k in _TOOL_FIELDS if k in snapshot}
