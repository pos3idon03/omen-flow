"""A step of a workflow that is linked to a standalone agent, instead of having a copy of it.

Its config has ``agent_link``: the ``agent_id``, and the ``version`` of the agent, or None for always the newest.
A step on the newest is stored without anything of the agent, which ``node_dal`` adds on every read: so it cannot be
out of date, and whoever reads a step sees a whole config. A step on a version is stored with the config of that
version, so it runs without the history. The step itself has only its instructions, which come after the task.
"""

from copy import deepcopy
from typing import Any

LINK = "agent_link"
INSTRUCTIONS = "step_instructions"
OF_THE_STEP = (LINK, INSTRUCTIONS, "position")
_HEADING = "\n\n## Only for this step\n"


def link_of(config: dict[str, Any] | None) -> dict[str, Any] | None:
    link = (config or {}).get(LINK)
    return link if isinstance(link, dict) and link.get("agent_id") else None


def follows(config: dict[str, Any] | None) -> str | None:
    """The id of the agent whose newest version this step has."""
    link = link_of(config)
    return str(link["agent_id"]) if link and not link.get("version") else None


def with_agent(config: dict[str, Any], agent_config: dict[str, Any] | None) -> dict[str, Any]:
    """The whole config of a step. ``agent_config`` is None when there is no such agent any more."""
    link = link_of(config)
    if not link:
        return config
    if agent_config is None:
        return {**config, LINK: {**link, "missing": True}}
    whole = {key: deepcopy(value) for key, value in agent_config.items() if key not in OF_THE_STEP}
    if added := _added(config):
        prompt = whole.get("prompt") or {}
        if isinstance(prompt, dict):
            whole["prompt"] = {**prompt, "task": f"{prompt.get('task') or ''}{added}"}
    return whole | {key: config[key] for key in OF_THE_STEP if key in config}


def of_the_agent(config: dict[str, Any]) -> dict[str, Any]:
    """What a whole config has from the agent."""
    own = {key: value for key, value in config.items() if key not in OF_THE_STEP}
    prompt, added = own.get("prompt"), _added(config)
    if added and isinstance(prompt, dict) and str(prompt.get("task") or "").endswith(added):
        own["prompt"] = {**prompt, "task": prompt["task"][: -len(added)]}
    return own


def to_store(config: dict[str, Any]) -> dict[str, Any]:
    link = link_of(config)
    if not link:
        return config
    step = {key: config[key] for key in OF_THE_STEP if key in config}
    step[LINK] = {"agent_id": str(link["agent_id"]), "version": link.get("version") or None}
    return step if follows(config) else {**of_the_agent(config), **step}


def unlinked(config: dict[str, Any]) -> dict[str, Any]:
    """The same step as a copy: it does the same, with the instructions in its own task."""
    return {key: value for key, value in config.items() if key not in (LINK, INSTRUCTIONS)} if LINK in config else config


def _added(config: dict[str, Any]) -> str:
    text = config.get(INSTRUCTIONS)
    return f"{_HEADING}{text.strip()}" if isinstance(text, str) and text.strip() else ""
