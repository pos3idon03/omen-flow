"""Format raw interrupt data into structured, human-friendly approval payloads.

Converts tool names into readable labels and extracts typed content previews
so the frontend can render clean approval cards instead of raw prompt dumps.
"""

from typing import Any

# ---------------------------------------------------------------------------
# Tool display-name registry
# ---------------------------------------------------------------------------
# Maps internal tool names to human-readable labels.  Tools not listed here
# fall back to an auto-generated label derived from the tool name itself.

_TOOL_DISPLAY_NAMES: dict[str, str] = {
    # Email
    "send_email": "Send Email",
    "gmail_send_email": "Send Gmail",
}

# ---------------------------------------------------------------------------
# Content-type extractors
# ---------------------------------------------------------------------------
# Each extractor receives (tool_name, tool_args) and returns a content_preview
# dict with a "type" key and type-specific fields.

_EMAIL_TOOLS = frozenset({
    "send_email",
    "gmail_send_email",
})


def get_tool_display_name(tool_name: str) -> str:
    """Return a human-readable label for a tool, with auto-generation fallback."""
    if tool_name in _TOOL_DISPLAY_NAMES:
        return _TOOL_DISPLAY_NAMES[tool_name]
    label = tool_name.replace("_", " ").strip()
    return label.title() if label else tool_name


def extract_content_preview(tool_name: str, tool_args: dict[str, Any]) -> dict[str, Any]:
    """Build a typed content preview dict from tool arguments."""
    if tool_name in _EMAIL_TOOLS:
        return _email_preview(tool_args)
    return _generic_preview(tool_args)


def format_guard_title(agent_name: str, tool_name: str) -> str:
    """Build a concise, readable approval title for a guard interrupt."""
    display = get_tool_display_name(tool_name)
    return f"{agent_name} wants to {display.lower()}"


def format_guard_description(tool_name: str, tool_args: dict[str, Any]) -> str:
    """Build a short description summarising the action for the approval card."""
    preview = extract_content_preview(tool_name, tool_args)
    preview_type = preview.get("type", "generic")

    if preview_type == "email":
        to = preview.get("to", "")
        subject = preview.get("subject", "")
        return f"To: {to}\nSubject: {subject}"

    pairs = [f"**{k}**: {v}" for k, v in preview.get("args", {}).items()]
    return "\n".join(pairs)[:2000] if pairs else ""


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

def _email_preview(args: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "email",
        "to": str(args.get("to", args.get("recipient", ""))),
        "subject": str(args.get("subject", "")),
        "body": str(args.get("body", args.get("content", "")))[:2000],
    }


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
    for k, v in list(args.items())[:8]:
        val = str(v)
        trimmed[k] = val if _looks_like_media_url(k, val) else val[:2000]
    return {"type": "generic", "args": trimmed}
