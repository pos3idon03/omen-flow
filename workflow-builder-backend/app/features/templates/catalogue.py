"""Templates / Artifacts as the planners see them: what each is for. Files, addresses and ids stay here."""

from __future__ import annotations

import json
from collections.abc import Sequence
from difflib import get_close_matches
from typing import Any

from app.dal import templates_dal

Artifact = dict[str, Any]

LOGO, IMAGE, PALETTE = "logo", "image", "palette"
_MAX_CHARS = 8_000  # of the whole list
_MAX_NAME, _MAX_DESCRIPTION, _MAX_TAGS, _MAX_COLORS = 255, 160, 8, 12


async def artifacts_here() -> list[Artifact]:
    """All of them, the newest first."""
    return await templates_dal.list_for_planners()


def list_for_the_model(artifacts: Sequence[Artifact]) -> str:
    """One line for each, as quoted data that cannot leave its line. The oldest are left out when there are too many."""
    lines, size = [], 0
    for artifact in artifacts:
        line = _line(artifact)
        size += len(line) + 1
        if size > _MAX_CHARS:
            lines.append(f"({len(artifacts) - len(lines)} older ones are not in this list. The person can tell you the name of one.)")
            break
        lines.append(line)
    return "\n".join(lines) or "none yet"


def _line(artifact: Artifact) -> str:
    parts = [f"- {artifact['category']}: {_quoted(artifact['name'], _MAX_NAME)}"]
    if about := artifact.get("description"):
        parts.append(_quoted(about, _MAX_DESCRIPTION))
    if tags := artifact.get("tags"):
        parts.append("tags " + ", ".join(_quoted(tag, 40) for tag in tags[:_MAX_TAGS]))
    if colors := artifact.get("colors"):
        parts.append("colours " + ", ".join(f"{_quoted(color['name'], 40)} {color['hex']}" for color in colors[:_MAX_COLORS]))
    return "; ".join(parts)


def _quoted(text: str, limit: int) -> str:
    return json.dumps(in_one_line(text)[:limit], ensure_ascii=False)


def in_one_line(text: str) -> str:
    return " ".join(text.split())


def find_artifact(said: str, artifacts: Sequence[Artifact]) -> list[Artifact]:
    """The artifacts that a planner means. None, or several, are a problem."""
    key = in_one_line(said).casefold()
    return [artifact for artifact in artifacts if in_one_line(artifact["name"]).casefold() == key]


def name_problem(said: str, artifacts: Sequence[Artifact]) -> str:
    """What is wrong with this name, as a sentence for the model that wrote it."""
    found = find_artifact(said, artifacts)
    if len(found) > 1:
        return f"several artifacts here have the name '{said}', so it cannot be used. Ask the user to rename one."
    if found:
        return ""
    names = {in_one_line(artifact["name"]).casefold(): artifact["name"] for artifact in artifacts}
    near = get_close_matches(in_one_line(said).casefold(), names, cutoff=0.4)
    closest = f" The closest are: {', '.join(names[name] for name in near)}." if near else ""
    return f"there is no artifact '{said}' here.{closest} Use one that is here, or none, and say what the user can upload."
