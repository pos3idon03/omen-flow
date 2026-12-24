"""Where the logo of an agent goes on its pictures, and what its config may say about that."""

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from app.dal import templates_dal
from app.features.templates.logo import Position, Size
from app.utils.errors import WorkflowBuilderError


class LogoPlacement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    position: Position = "bottom_right"
    size: Size = "small"


def placement_in(config: dict[str, Any]) -> dict[str, str]:
    """The default for a config that has none, or a wrong one of an earlier version."""
    try:
        return LogoPlacement.model_validate(config.get("logo_placement") or {}).model_dump()
    except ValidationError:
        return LogoPlacement().model_dump()


def is_id(one: Any) -> bool:
    """Whether the database can look for it."""
    try:
        return isinstance(one, str) and str(uuid.UUID(one)) == one.lower()
    except ValueError:
        return False


async def validate_artifacts(config: dict[str, Any]) -> None:
    """Raise a 422 for a place that does not exist, for what is no id, or for more than one logo. Deleted artifacts are no fault."""
    try:
        LogoPlacement.model_validate(config.get("logo_placement") or {})
    except ValidationError:
        raise WorkflowBuilderError("The place or the size of the logo does not exist.", status_code=422) from None
    ids = config.get("template_ids") or []
    if not isinstance(ids, list) or not all(map(is_id, ids)):
        raise WorkflowBuilderError("One of the Templates / Artifacts has no valid id. Please choose them again.", status_code=422)
    if len(ids) > 1 and sum(row["category"] == "logo" for row in await templates_dal.get_templates_by_ids(ids)) > 1:
        raise WorkflowBuilderError("An agent can have only one logo.", status_code=422)
