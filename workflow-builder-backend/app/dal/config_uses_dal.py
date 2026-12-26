"""Which agents and steps of workflows name something of a library in their config."""

from typing import Any

from app.dal import agent_dal, node_dal, workflow_dal
from app.dal.database import db_manager
from app.dal.many_rows import all_pages


def rows_with(table: str, columns: str, part: dict[str, Any], order: str) -> list[dict[str, Any]]:
    """The rows of ``table`` whose config contains ``part``."""
    return all_pages(lambda: db_manager.table(table).select(columns).contains("config", part).order(order).order("id"))


async def agents_and_steps_with(part: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The agents and the steps whose config contains ``part``. A step comes with its ``workflow_name``."""
    agents = rows_with(agent_dal.TABLE, "id, name, config", part, "name")
    steps = rows_with(node_dal.TABLE, "id, name, workflow_id, config", part, "name")
    workflows = await workflow_dal.list_workflows_by_ids(list(dict.fromkeys(str(step["workflow_id"]) for step in steps)))
    names = {str(row["id"]): row["name"] for row in workflows}
    steps = [{**step, "workflow_name": names[str(step["workflow_id"])]} for step in steps if str(step["workflow_id"]) in names]
    return agents, sorted(steps, key=lambda step: (step["workflow_name"], step["name"]))
