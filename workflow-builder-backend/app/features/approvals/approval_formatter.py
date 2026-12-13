"""Format raw interrupt data into structured, human-friendly approval payloads.

Converts tool names into readable labels and extracts typed content previews
so the frontend can render clean approval cards instead of raw prompt dumps.
"""

import json
import re
import unicodedata
from typing import Any


def get_tool_display_name(tool_name: str) -> str:
    """Return a human-readable label generated from the tool name."""
    label = tool_name.replace("_", " ").strip()
    return label.title() if label else tool_name


TOOL_FAILURE = "tool_failure"  # the type of that question, and ``question`` in the metadata of its approval
SHORTENED = "… (shortened)"
# Of one argument in a question that Slack or Telegram shows: no message has room for more.
MAX_ARGUMENT_IN_MESSAGE = 4000
# Of all arguments of an approval together, without their names. Nobody can approve an action with more.
MAX_ARGUMENTS_SHOWN = 50_000


def clip_for_review(text: str, limit: int = 2000) -> str:
    """At most ``limit`` characters of ``text``; a reviewer is told when some were cut."""
    return text if len(text) <= limit else f"{text[:limit]}\n{SHORTENED}"


def _is_clipped(text: Any) -> bool:
    return isinstance(text, str) and text.endswith(f"\n{SHORTENED}")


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


# Drawn as nothing or as a space although they are letters or marks: what Unicode lets a program leave out.
_BLANK = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0000-\U000e0fff]")


def _is_hidden(char: str) -> bool:
    """Whether nobody could see this character, or it changes the order or the lines of the text."""
    return char != " " and (unicodedata.category(char)[0] in "CZ" or bool(_BLANK.match(char)))


def _quote(value: Any) -> str:
    """``value`` as JSON on one line, so that it cannot look like another argument. Nothing in it is hidden."""
    text = json.dumps(value, ensure_ascii=False, default=str)
    return "".join(json.dumps(char)[1:-1] if _is_hidden(char) else char for char in text)


def format_arguments(args: dict[str, Any]) -> str:
    """One ``"name": "value"`` line for each argument."""
    return "\n".join(f"{_quote(str(k))}: {_quote(v)}" for k, v in args.items())


def slack_content(asked: dict[str, Any]) -> tuple[str | None, bool]:
    """What Slack shows of a question besides its prompt, and whether arguments in it are cut already."""
    if asked.get("interrupt_type") != "guard" or not asked.get("tool_name"):
        return asked.get("interrupt_content"), False
    args = asked.get("slack_tool_args") or mask_secrets(asked.get("tool_args") or {})
    return format_arguments(args), any(_is_clipped(value) for value in args.values())


def extract_content_preview(tool_name: str, tool_args: dict[str, Any]) -> dict[str, Any]:
    """The arguments as the app shows them, with ``too_long`` when they had to be cut (see ``is_too_long``)."""
    texts = {k: str(v) for k, v in tool_args.items()}
    if sum(map(len, texts.values())) <= MAX_ARGUMENTS_SHOWN:
        return {"type": "generic", "args": texts}
    left = MAX_ARGUMENTS_SHOWN
    shown: dict[str, str] = {}
    for name, text in texts.items():
        shown[name] = clip_for_review(text, left)
        left = max(0, left - len(text))
    return {"type": "generic", "args": shown, "too_long": True}


def is_too_long(metadata: dict[str, Any] | None) -> bool:
    """Whether the approval with this metadata does not show its whole action, so nobody can approve it."""
    return bool(((metadata or {}).get("content_preview") or {}).get("too_long"))


def format_guard_title(agent_name: str, tool_name: str) -> str:
    """Build a concise, readable approval title for a guard interrupt."""
    display = get_tool_display_name(tool_name)
    return f"{agent_name} wants to {display.lower()}"


def format_guard_description(tool_name: str, tool_args: dict[str, Any]) -> str:
    """Build a short description summarising the action for the approval card."""
    texts = {k: clip_for_review(str(v)) for k, v in tool_args.items()}
    return "\n".join(f"**{k}**: {v if len(v.splitlines()) <= 1 else _quote(v)}" for k, v in texts.items())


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


def format_failure_metadata(asked: dict[str, Any]) -> dict[str, Any]:
    """Marks a question about a tool that keeps failing: its answer is guidance and lets no action through."""
    return {
        "question": TOOL_FAILURE, "tool_name": asked.get("tool_name"), "failure": asked.get("interrupt_prompt") or "",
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
