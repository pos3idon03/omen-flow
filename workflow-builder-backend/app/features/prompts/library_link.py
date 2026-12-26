"""How the prompt of an agent compares with the prompt of the library that it is linked to.

An agent runs on the text in its own config, so a change of the library changes no agent by itself. Next to
``prompt_id`` the config keeps ``prompt_base``: the text of the library as it was taken. It tells a newer text of the
library from one that was edited in the agent. The builder has the same rules in ``utils/promptLink.ts``.
"""

from typing import Any

from app.dtos.uses_dto import LinkState

# What an agent reads of its prompt. "examples" are kept, but no agent is told them.
FIELDS = ("role", "task", "constraints", "structure")


def link_state(config: dict[str, Any], library: dict[str, Any]) -> LinkState:
    text, now = _texts(config.get("prompt")), _texts(library)
    if text == now:
        return "current"
    if not isinstance(config.get("prompt_base"), dict):
        return "differs"
    base = _texts(config["prompt_base"])
    if base == now:
        return "changed"
    return "behind" if base == text else "behind_and_changed"


def _texts(prompt: Any) -> list[str]:
    prompt = prompt if isinstance(prompt, dict) else {}
    return [str(prompt.get(field) or "").strip() for field in FIELDS]
