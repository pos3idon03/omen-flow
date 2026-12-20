"""Request/Response DTOs for the library of skills."""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

SkillSource = Literal["editor", "upload", "github"]


class CreateSkillRequest(BaseModel):
    """A skill written in the editor. The same rules apply as to an uploaded SKILL.md."""

    name: str = Field(..., description="Lowercase letters, digits and single hyphens", examples=["web-research"])
    description: str = Field(
        ..., description="What the skill does and when to use it. Agents choose skills by this.",
        examples=["Researches a topic on the web and writes a cited report. Use when the user wants a report."],
    )
    body: str = Field("", description="The instructions: SKILL.md without its header")
    files: dict[str, str] = Field(
        default_factory=dict, description="Other text files of the skill by their path, such as references/format.md",
    )


class UpdateSkillRequest(BaseModel):
    """Partial update. Only supplied fields are changed; the skill must still follow every rule."""

    name: Optional[str] = None
    description: Optional[str] = None
    body: Optional[str] = None
    files: Optional[dict[str, str]] = Field(None, description="Replaces all other files when given")


class ImportSkillRequest(BaseModel):
    url: str = Field(
        ..., max_length=500, description="A folder of a public GitHub repository",
        examples=["https://github.com/tavily-ai/skills/tree/main/skills/tavily-search"],
    )


class DraftSkillRequest(BaseModel):
    request: str = Field(
        ..., min_length=1, max_length=4000, description="What the skill should teach an agent to do",
        examples=["Write the weekly sales report from the spreadsheet, with a chart and three key points"],
    )
    tool_ids: list[str] = Field(
        default_factory=list, max_length=20, description="Toolkits the agent will have, which the skill may name",
    )


class DraftSkillResponse(BaseModel):
    """A draft that follows every rule of a skill. It is not saved."""

    name: str
    description: str
    body: str


class SkillSummary(BaseModel):
    id: str
    name: str
    description: str
    source: SkillSource
    source_url: Optional[str] = None
    required_tools: list[str] = Field(description="The tools that the skill names in allowed-tools")
    has_scripts: bool = Field(description="The skill holds code. It is kept, and agents see it as text only.")
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class SkillResponse(SkillSummary):
    body: str
    header: dict[str, Any] = Field(description="The fields of the header besides name and description")
    files: dict[str, str]
    warnings: list[str] = Field(default_factory=list, description="What the builder should know, after a save")


class SkillListResponse(BaseModel):
    skills: list[SkillSummary]
    total: int
