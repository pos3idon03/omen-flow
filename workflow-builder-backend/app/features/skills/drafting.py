"""A skill drafted by the primary model from what the builder asks. It is checked like an upload and not saved."""

import re

from app.dal import tool_dal
from app.features.skills import package
from app.features.skills.for_agents import as_uuid
from app.features.skills.package import SkillPackage
from app.features.tools.tool_instructions import ask_the_primary_model
from app.utils.errors import SkillPackageError, ToolNotFoundError, WorkflowBuilderError

MAX_INSTRUCTIONS_CHARS = 4000  # of each toolkit, in what the model is told

DRAFT_SYSTEM_PROMPT = f"""\
You write Agent Skills: instructions that teach an AI agent how to do one kind of task well.

Return exactly one SKILL.md file and nothing else:
---
name: <lowercase letters, digits and single hyphens, at most {package.MAX_NAME} characters>
description: <one or two sentences: what the skill does and when to use it, at most {package.MAX_DESCRIPTION} \
characters, without the characters < and >>
---
<the body in Markdown>

The agent first sees only the name and the description and reads the body when its task calls for it, so the \
description must say plainly when the skill applies.
In the body, be concise and imperative: the steps to follow, the checks to make, the form of the result, and \
common mistakes to avoid. Name only tools from the list you are given, by their exact names; a skill gives the \
agent no tools. Do not invent facts, addresses or data.
"""


async def draft_skill(request: str, tool_ids: list[str]) -> SkillPackage:
    """Raises ``ToolNotFoundError`` for a toolkit that does not exist, and ``WorkflowBuilderError`` when the draft
    does not follow the rules of a skill, or the request holds personal data."""
    content = f"The skill to write:\n{request.strip()}{await _toolkits(tool_ids)}"
    reply = await ask_the_primary_model(
        DRAFT_SYSTEM_PROMPT, content,
        "This request, or the instructions of the chosen tools, hold what looks like personal data, such as an "
        "e-mail address or a phone number. The guard would remove it from the skill, so nothing was drafted.",
    )
    try:
        return package.from_skill_md(_unfenced(reply))
    except SkillPackageError as e:
        raise WorkflowBuilderError(
            f"The model's draft did not follow the rules of a skill ({e.message}). Please try again.", status_code=502,
        ) from None


async def _toolkits(tool_ids: list[str]) -> str:
    ids = [as_uuid(i) for i in tool_ids]
    if missing := [raw for raw, i in zip(tool_ids, ids, strict=True) if i is None]:
        raise ToolNotFoundError(missing[0])
    rows = {str(r["id"]): r for r in await tool_dal.get_tools_by_ids(list(dict.fromkeys(ids)))}
    if missing := [i for i in ids if i not in rows]:
        raise ToolNotFoundError(missing[0])
    if not rows:
        return "\n\nNo tools were chosen: write the skill so that it needs none, or names none."
    parts = []
    for row in rows.values():
        instructions = (row.get("instructions") or "")[:MAX_INSTRUCTIONS_CHARS]
        parts.append(f"### {row.get('name')}\n{row.get('description') or ''}\n{instructions}".rstrip())
    return "\n\nThe tools the agent will have, with their instructions:\n\n" + "\n\n".join(parts)


_FENCE = re.compile(r"```[a-zA-Z]*\n(.*?)```", re.DOTALL)


def _unfenced(reply: str) -> str:
    """The file, when the model put it in a code fence after all."""
    text = reply.strip()
    if text.startswith("---"):
        return text
    found = _FENCE.search(text)
    return found.group(1) if found else text
