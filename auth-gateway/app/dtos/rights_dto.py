from pydantic import BaseModel


class WorkflowRight(BaseModel):
    workflow_id: str
    access_level: str


class UserRights(BaseModel):
    """What one user may do now. Nothing in it says who they are."""

    platform_role: str | None = None
    workflow_access: list[WorkflowRight] = []
