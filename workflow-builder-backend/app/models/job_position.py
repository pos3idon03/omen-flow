"""Job Position model for organizational grouping above workflows and agents."""

import uuid

from pydantic import BaseModel, Field


class JobPosition(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str = Field(default="", description="Job position title (e.g. Senior Developer)")
    description: str = Field(default="", description="Responsibilities and scope")
    department_id: uuid.UUID | None = Field(default=None, description="Owning department")
    icon: str = Field(default="Briefcase", description="Lucide icon name for visual identification")
    icon_color: str = Field(default="bg-slate-500", description="Tailwind background class for icon color")
