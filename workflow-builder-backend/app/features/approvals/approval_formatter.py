"""Format raw interrupt data into structured, human-friendly approval payloads.

Converts tool names into readable labels and extracts typed content previews
so the frontend can render clean approval cards instead of raw prompt dumps.
"""

import json
import re
from typing import Any


def get_tool_display_name(tool_name: str) -> str:
    """Return a human-readable label generated from the tool name."""
    label = tool_name.replace("_", " ").strip()
    return label.title() if label else tool_name


SHORTENED = "… (shortened)"


def clip_for_review(text: str, limit: int = 2000) -> str:
    """At most ``limit`` characters of ``text``; a reviewer is told when some were cut."""
    return text if len(text) <= limit else f"{text[:limit]}\n{SHORTENED}"


_SECRET_NAMES = (
    "token", "secret", "password", "passwd", "pwd", "passphrase", "apikey", "accesskey", "privatekey",
    "authorization", "credential", "cookie",
)
MASKED = "••••"


def mask_secrets(value: Any) -> Any:
    """``value`` without anything stored under a name that looks like a secret, at any depth.

    Text that holds a JSON object or list is searched as well.
    """
    if isinstance(value, dict):
        return {
            k: MASKED if _names_a_secret(str(k)) else mask_secrets(v) for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [mask_secrets(v) for v in value]
    if isinstance(value, str) and value.lstrip()[:1] in ("{", "["):
        try:
            parsed = json.loads(value)
        except (ValueError, RecursionError):
            return value
        masked = mask_secrets(parsed)
        return value if masked == parsed else json.dumps(masked, ensure_ascii=False)
    return value


def _names_a_secret(name: str) -> bool:
    plain = re.sub(r"[^a-z]", "", name.lower())
    return any(secret in plain for secret in _SECRET_NAMES)


# Characters that end a line or change the reading direction, left alone by json.dumps.
_INVISIBLE = re.compile("[\x7f-\x9f\u2028-\u202e\u2066-\u2069]")


def _quote(value: Any) -> str:
    """``value`` as JSON on one line, so that it cannot look like another argument."""
    text = json.dumps(value, ensure_ascii=False, default=str)
    return _INVISIBLE.sub(lambda m: f"\\u{ord(m.group()):04x}", text)


def format_arguments(args: dict[str, Any]) -> str:
    """One ``"name": "value"`` line for each argument."""
    return "\n".join(f"{_quote(str(k))}: {_quote(v)}" for k, v in args.items())


def extract_content_preview(tool_name: str, tool_args: dict[str, Any]) -> dict[str, Any]:
    """Build a typed content preview dict from tool arguments."""
    return _generic_preview(tool_args)


def format_guard_title(agent_name: str, tool_name: str) -> str:
    """Build a concise, readable approval title for a guard interrupt."""
    display = get_tool_display_name(tool_name)
    return f"{agent_name} wants to {display.lower()}"


def format_guard_description(tool_name: str, tool_args: dict[str, Any]) -> str:
    """Build a short description summarising the action for the approval card."""
    preview = extract_content_preview(tool_name, tool_args)
    return "\n".join(
        f"**{k}**: {v if len(v.splitlines()) <= 1 else _quote(v)}"
        for k, v in preview.get("args", {}).items()
    )


def format_guard_metadata(
    agent_name: str,
    tool_name: str,
    tool_args: dict[str, Any],
) -> dict[str, Any]:
    """Build the full structured metadata dict for a guard approval."""
    return {
        "agent_name": agent_name,
        "action_type": "guard",
        "tool_name": tool_name,
        "tool_display_name": get_tool_display_name(tool_name),
        "content_preview": extract_content_preview(tool_name, tool_args),
    }


def format_human_metadata(
    node_name: str,
    interrupt_type: str,
) -> dict[str, Any]:
    """Build structured metadata for a human-node (approver/clarifier) approval."""
    return {
        "agent_name": node_name,
        "action_type": interrupt_type,
        "tool_name": None,
        "tool_display_name": None,
        "content_preview": {"type": "review"},
    }


def format_gate_metadata(node_name: str) -> dict[str, Any]:
    """Build structured metadata for a supervisor gate approval."""
    return {
        "agent_name": node_name,
        "action_type": "gate",
        "tool_name": None,
        "tool_display_name": None,
        "content_preview": {"type": "review"},
    }


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

_MEDIA_URL_KEYWORDS = frozenset({"url", "image", "video", "photo", "media", "thumbnail", "src"})
_MEDIA_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg",
                     ".mp4", ".webm", ".mov", ".avi", ".mkv")


def _looks_like_media_url(key: str, value: str) -> bool:
    """Heuristic: keep full value if it looks like a media URL."""
    key_lower = key.lower()
    if not value.startswith(("http://", "https://")):
        return False
    if any(kw in key_lower for kw in _MEDIA_URL_KEYWORDS):
        return True
    try:
        path = value.split("?")[0].lower()
        if path.endswith(_MEDIA_EXTENSIONS):
            return True
    except Exception:
        pass
    return False


def _generic_preview(args: dict[str, Any]) -> dict[str, Any]:
    trimmed: dict[str, str] = {}
    for k, v in args.items():
        val = str(v)
        trimmed[k] = val if _looks_like_media_url(k, val) else clip_for_review(val)
    return {"type": "generic", "args": trimmed}
