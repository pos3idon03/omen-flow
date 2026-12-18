"""Serializers that extract versionable content from DB rows.

Only content fields are included in versioned snapshots. Metadata
(id, timestamps, source) and security-sensitive fields (api_key, url,
command, args, env, headers)
are deliberately excluded.
"""

import json
from typing import Any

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


def deserialize_snapshot(raw: str) -> dict[str, Any]:
    """Parse a JSON snapshot string back into a dict."""
    return json.loads(raw)


def tool_texts(snapshot: dict[str, Any]) -> dict[str, Any]:
    """What a restore may write to a tool: its texts, never how it is reached or with which secrets."""
    return {k: snapshot[k] for k in _TOOL_FIELDS if k in snapshot}
