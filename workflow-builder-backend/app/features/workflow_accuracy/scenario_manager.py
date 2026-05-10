"""Scenario CRUD orchestration with per-workflow cap enforcement."""

from typing import Any

from pydantic import BaseModel

from app.dal import workflow_accuracy_dal as dal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)

MAX_SCENARIOS = dal.MAX_SCENARIOS_PER_WORKFLOW


class ScenarioLimitExceeded(WorkflowBuilderError):
    def __init__(self, workflow_id: str) -> None:
        super().__init__(
            status_code=400,
            message=f"Workflow {workflow_id} already has the maximum of {MAX_SCENARIOS} scenarios.",
        )


def _serialize_attachments(attachments: list[Any] | None) -> list[dict[str, Any]]:
    """Convert a list of Pydantic models or dicts into plain dicts for JSONB storage."""
    if not attachments:
        return []
    return [
        a.model_dump() if isinstance(a, BaseModel) else a
        for a in attachments
    ]


async def add_scenario(
    workflow_id: str,
    input_message: str,
    expected_output: str,
    tags: list[str] | None = None,
    input_attachments: list[Any] | None = None,
    expected_output_attachments: list[Any] | None = None,
) -> dict[str, Any]:
    current = await dal.count_scenarios(workflow_id)
    if current >= MAX_SCENARIOS:
        raise ScenarioLimitExceeded(workflow_id)

    data: dict[str, Any] = {
        "workflow_id": workflow_id,
        "input_message": input_message,
        "expected_output": expected_output,
        "tags": tags or [],
        "status": "approved",
        "input_attachments": _serialize_attachments(input_attachments),
        "expected_output_attachments": _serialize_attachments(expected_output_attachments),
    }
    row = await dal.create_scenario(data)
    logger.info("Scenario created: id=%s workflow=%s", row["id"], workflow_id)
    return row


async def list_scenarios(
    workflow_id: str,
    *,
    status: str | None = None,
) -> list[dict[str, Any]]:
    return await dal.list_scenarios(workflow_id, status=status)


async def update_scenario(
    scenario_id: str,
    data: dict[str, Any],
) -> dict[str, Any] | None:
    allowed = ("input_message", "expected_output", "status", "tags",
               "input_attachments", "expected_output_attachments")
    clean: dict[str, Any] = {}
    for key in allowed:
        if key in data and data[key] is not None:
            if key in ("input_attachments", "expected_output_attachments"):
                clean[key] = _serialize_attachments(data[key])
            else:
                clean[key] = data[key]
    if not clean:
        return await dal.get_scenario(scenario_id)
    return await dal.update_scenario(scenario_id, clean)


async def delete_scenario(scenario_id: str) -> bool:
    deleted = await dal.delete_scenario(scenario_id)
    if deleted:
        logger.info("Scenario deleted: id=%s", scenario_id)
    return deleted
