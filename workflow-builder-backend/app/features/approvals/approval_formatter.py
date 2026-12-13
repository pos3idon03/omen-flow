"""Format raw interrupt data into structured, human-friendly approval payloads.

Converts tool names into readable labels and extracts typed content previews
so the frontend can render clean approval cards instead of raw prompt dumps.
"""

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any


def get_tool_display_name(tool_name: str) -> str:
    """Return a human-readable label generated from the tool name."""
    label = tool_name.replace("_", " ").strip()
    return label.title() if label else tool_name


TOOL_FAILURE = "tool_failure"  # the type of that question, and ``question`` in the metadata of its approval
SHORTENED = "… (shortened)"
# Of one argument in a question that Slack or Telegram shows: no message has room for more.
MAX_ARGUMENT_IN_MESSAGE = 4000
# Of all arguments of an approval together, with their names. Nobody can approve an action with more.
MAX_ARGUMENTS_SHOWN = 50_000


def clip_for_review(text: str, limit: int = 2000) -> str:
    """At most ``limit`` characters of ``text``; a reviewer is told when some were cut."""
    return text if len(text) <= limit else f"{text[:limit]}\n{SHORTENED}"


def _is_clipped(text: Any) -> bool:
    return isinstance(text, str) and text.endswith(f"\n{SHORTENED}")


# The words of a name, or two that follow each other, that mean a secret. Also in the plural.
_SECRET_WORDS = frozenset({"passphrase", "accesskey", "privatekey", "secretkey", "authorization", "credential"})
# Here the end of the word is enough: "dbpassword", "bearertoken".
_SECRET_ENDINGS = ("password", "passwd", "pwd", "secret", "token", "cookie", "apikey")
# The words of snake_case, kebab-case and camelCase, where "APIKey" is two.
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
MASKED = "••••"


@dataclass
class Hidden:
    """What ``mask_secrets`` has hidden."""

    names: list[str] = field(default_factory=list)
    has_group: bool = False  # an object or a list, or text was written anew: nobody can tell how much is not shown


def mask_secrets(value: Any, hidden: Hidden | None = None) -> Any:
    """``value`` without anything stored under a name that looks like a secret, at any depth.

    Text that holds a JSON object or list is searched as well. ``hidden`` collects what was masked.
    """
    hidden = Hidden() if hidden is None else hidden
    if isinstance(value, dict):
        return {k: _mask(str(k), v, hidden) if _names_a_secret(str(k), v) else mask_secrets(v, hidden) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_secrets(v, hidden) for v in value]
    if _looks_like_json(value):
        try:
            parsed = json.loads(value)
        except (ValueError, RecursionError):
            return value
        masked = mask_secrets(parsed, hidden)
        if masked == parsed:
            return value
        hidden.has_group = True  # written anew, it can say something else than the text that runs
        return json.dumps(masked, ensure_ascii=False)
    return value


def _looks_like_json(value: Any) -> bool:
    """Whether it is the text of an object or a list, as it begins."""
    return isinstance(value, str) and value.lstrip()[:1] in ("{", "[")


def _mask(name: str, value: Any, hidden: Hidden) -> str:
    if name not in hidden.names:
        hidden.names.append(name)
    if isinstance(value, (dict, list, tuple)) or _looks_like_json(value):
        hidden.has_group = True
    return MASKED


def _names_a_secret(name: str, value: Any) -> bool:
    words = [word.lower() for word in _WORD.findall(name)]
    words += [first + second for first, second in zip(words, words[1:])]
    if isinstance(value, (int, float)):  # "max_tokens" is an amount
        words = [word for word in words if not word.endswith("tokens")]
    singular = [word.removesuffix("s") for word in words]
    return any(word in _SECRET_WORDS or word.endswith(_SECRET_ENDINGS) for word in singular)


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


@dataclass(frozen=True)
class ChannelContent:
    """What Slack or Telegram shows of a question besides its prompt."""

    text: str | None
    is_cut: bool = False  # arguments in it are cut already
    hides: bool = False  # a value in it is masked
    hides_group: bool = False  # or an object or a list is, or nobody knows what
    hidden_names: tuple[str, ...] = ()

    @property
    def hidden_line(self) -> str:
        """Names each hidden argument. Empty when nothing is hidden."""
        return f"Hidden here: {', '.join(map(_quote, self.hidden_names))}." if self.hidden_names else ""


def slack_content(asked: dict[str, Any]) -> ChannelContent:
    """See ``ChannelContent``. The message and the decision about an answer both ask here."""
    if asked.get("interrupt_type") != "guard" or not asked.get("tool_name"):
        return ChannelContent(asked.get("interrupt_content"))
    args = asked.get("slack_tool_args") or mask_secrets(asked.get("tool_args") or {})
    text, hidden = format_arguments(args), asked.get("hidden_args")
    return ChannelContent(
        text,
        is_cut=any(_is_clipped(value) for value in args.values()),
        hides=bool(hidden) or MASKED in text,
        # A question from before this was recorded does not say what its mask hides.
        hides_group=bool(hidden["has_group"]) if hidden else MASKED in text,
        hidden_names=tuple(hidden["names"]) if hidden else (),
    )


def extract_content_preview(tool_name: str, tool_args: dict[str, Any]) -> dict[str, Any]:
    """The arguments as the app shows them, with ``too_long`` when they had to be cut (see ``is_too_long``)."""
    texts = {k: str(v) for k, v in tool_args.items()}
    names = "".join(texts)
    left = MAX_ARGUMENTS_SHOWN - len(names)
    if sum(map(len, texts.values())) <= left:
        return {"type": "generic", "args": texts}
    if left < 0:
        return {"type": "generic", "args": {clip_for_review(names, MAX_ARGUMENTS_SHOWN): ""}, "too_long": True}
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
