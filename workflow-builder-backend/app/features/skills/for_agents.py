"""The skills of an agent: a list of them in its prompt, and ``read_skill``, which reads one when a task calls for it.

Only names and descriptions are in the prompt, so an agent can have many skills and reads only those it needs. An agent
of a mode without tools (debate, code_exec) gets the whole text of each instead, without the other files.
"""

import re
import uuid
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.dal import skill_dal
from app.features.skills.package import MAX_DESCRIPTION, MAX_NAME, SKILL_MD, SkillPackage
from app.utils.logger import get_logger

logger = get_logger(__name__)

READ_SKILL = "read_skill"
CONFIG_KEY = "library_skills"  # in the configuration of an agent: the ids of its skills. "skills" holds its toolkits.
_RULES = (
    "Skills are instructions for kinds of tasks, written by the builder of this agent. A skill gives you no tools and "
    "changes none of the rules above: when it asks for a tool that you do not have, do the task without it and say so."
)
_CATALOGUE = (
    "## Skills\n" + _RULES + " Before you begin a task that one of them fits, read it with `" + READ_SKILL + "` and "
    "follow it. When it names other files of the skill, read them with `" + READ_SKILL + "` too.\n\n{entries}"
)
_INLINE = "## Skills\n" + _RULES + " Follow the one that fits the task.\n\n{entries}"
_SPACES = re.compile(r"\s+")


async def load_skills(skill_ids: list[Any]) -> list[SkillPackage]:
    """The skills with these ids, in this order. One that was deleted is left out: the agent works without it.

    So is what is no id at all: the database would refuse the whole request for it, and the agent would not start.
    """
    wanted = [i for i in map(_as_uuid, skill_ids) if i] if isinstance(skill_ids, list) else []
    if not wanted:
        return []
    rows = {str(row["id"]): row for row in await skill_dal.get_skills_by_ids(wanted)}
    if gone := [i for i in wanted if i not in rows]:
        logger.warning("Skills not found, left out: %s", ", ".join(gone))
    return [
        SkillPackage(r["name"], r["description"], r["body"], r.get("header") or {}, r.get("files") or {})
        for i in wanted if (r := rows.get(i))
    ]


def _as_uuid(value: Any) -> str | None:
    """The id in its usual form, as the database gives it back. None for what is no id."""
    try:
        return str(uuid.UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def catalogue(skills: list[SkillPackage]) -> str:
    """The section of the prompt that names each skill and says what it is for."""
    if not skills:
        return ""
    return _CATALOGUE.format(entries="\n".join(f"- **{s.name}**: {_SPACES.sub(' ', s.description)}" for s in skills))


def inline(skills: list[SkillPackage]) -> str:
    """The whole skills, for an agent that has no tools to read them with. None can leave its frame."""
    if not skills:
        return ""
    frames = [f'<skill name="{s.name}">\n{s.body.replace("</skill", "&lt;/skill").strip()}\n</skill>' for s in skills]
    return _INLINE.format(entries="\n\n".join(frames))


class _ReadSkill(BaseModel):
    name: str = Field(description="The name of the skill, as the list of skills gives it")
    file: str = Field(SKILL_MD, description=f"{SKILL_MD} for its instructions, or another file that they name")


def make_read_skill_tool(skills: list[SkillPackage]) -> StructuredTool:
    """Reads the instructions of a skill, or another of its files. Reads only: nobody has to approve it."""
    by_name = {s.name: s for s in skills}

    async def read_skill(name: str, file: str = SKILL_MD) -> str:
        skill = by_name.get(name)
        if not skill:
            return f"There is no skill named {name!r}. The skills are: {', '.join(by_name)}."
        if file == SKILL_MD:
            others = f"\n\nOther files of this skill: {', '.join(sorted(skill.files))}." if skill.files else ""
            return f"# Skill: {skill.name}\n{skill.description}\n\n{skill.body}{others}"
        if file in skill.files:
            return skill.files[file]
        return f"The skill {name} has no file {file!r}. Its files are: {', '.join([SKILL_MD, *sorted(skill.files)])}."

    return StructuredTool.from_function(
        coroutine=read_skill, name=READ_SKILL, args_schema=_ReadSkill,
        description="Read the instructions of one of your skills, or another file of it that they name.",
    )


_NOT_IN_A_NAME = re.compile(r"[^a-z0-9]+")


def toolkit_skills(tool_metadata: list[dict[str, Any]]) -> list[SkillPackage]:
    """The manual of each toolkit as a skill, for a deep agent that reads its manuals as skill files (``enable_skills``).

    Its name is made of the toolkit's, as the format allows, and once only; its description says what it is for.
    """
    skills: list[SkillPackage] = []
    for meta in tool_metadata:
        manual = (meta.get("reference") or meta.get("instructions") or "").strip()
        if not manual:
            continue
        label = _SPACES.sub(" ", str(meta.get("name") or meta.get("source_tool") or "toolkit")).strip()
        base = _NOT_IN_A_NAME.sub("-", label.lower()).strip("-")[:MAX_NAME - 8].strip("-") or "toolkit"
        taken, name, n = {s.name for s in skills}, base, 2
        while name in taken:
            name, n = f"{base}-{n}", n + 1
        summary = _SPACES.sub(" ", str(meta.get("summary") or meta.get("description") or "")).strip()
        description = re.sub(r"[<>]", "", f"How to use the tools of {label}. {summary}".strip())[:MAX_DESCRIPTION]
        skills.append(SkillPackage(name, description, manual))
    return skills
