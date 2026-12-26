"""Who uses something that is shared: a prompt, a skill or an agent."""

from typing import Literal, Optional

from pydantic import BaseModel, Field

LinkState = Literal["current", "behind", "changed", "behind_and_changed", "differs", "follows"]
_STATE = (
    "How the text compares with the library. behind: the library has a newer one. changed: it was edited there. "
    "differs: linked before it was kept which of the two it is. follows: always has the newest. Null for what is not copied, such as a skill"
)


class AgentUse(BaseModel):
    id: str
    name: str
    state: Optional[LinkState] = Field(None, description=_STATE)


class StepUse(AgentUse):
    """A step of a workflow."""

    workflow_id: str
    workflow_name: str


class UsesResponse(BaseModel):
    agents: list[AgentUse] = Field(description="Standalone agents, by name")
    steps: list[StepUse] = Field(description="Steps of workflows, by the name of the workflow")
