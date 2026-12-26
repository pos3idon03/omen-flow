"""Steps of workflows that are linked to a standalone agent: what is saved for them, and which there are."""

from typing import Any

from app.dal import agent_dal, config_uses_dal
from app.features.versioning import version_service
from app.features.versioning.secrets import with_secrets_of
from app.models.agent_link import INSTRUCTIONS, LINK, follows, link_of, of_the_agent, with_agent
from app.utils.errors import AgentOfStepGoneError, WorkflowBuilderError

THE_CURRENT = "current"  # as a version: the one that the agent has now
MAX_INSTRUCTIONS = 20_000


async def settled(node_type: str, config: dict[str, Any], stored: dict[str, Any] | None = None) -> dict[str, Any]:
    """The whole config to save for a step. That of a linked one comes from the agent, whatever was sent.

    ``stored`` is the config that the step has: a step stays on its version also when the history or the agent is gone.
    """
    if config.get(LINK) is None:
        return {key: value for key, value in config.items() if key not in (LINK, INSTRUCTIONS)}
    link = link_of(config)
    if not link or node_type != "agent":
        raise WorkflowBuilderError("Only an agent step can be linked to an agent, by the id of that agent.", status_code=422)
    text = config.get(INSTRUCTIONS) or ""
    if not isinstance(text, str) or len(text) > MAX_INSTRUCTIONS:
        raise WorkflowBuilderError(
            f"The instructions for this step must be a text of at most {MAX_INSTRUCTIONS:,} characters.", status_code=422,
        )
    agent_id, version = str(link["agent_id"]), str(link.get("version") or "") or None
    before = link_of(stored)
    if version and before and (before["agent_id"], before.get("version")) == (agent_id, version):
        return with_agent(config, of_the_agent(stored or {}))

    agent = await agent_dal.get_agent(agent_id)
    if not agent:
        raise AgentOfStepGoneError()
    whole = agent.get("config") or {}
    if version == THE_CURRENT:
        version = await version_service.current_version_of_agent(agent)
    elif version:
        try:
            snapshot = await version_service.get_version(version_service.ENTITY_AGENT, str(agent["id"]), version)
        except Exception:
            raise WorkflowBuilderError("This version of the agent was not found. Please choose another one.", status_code=422) from None
        whole = with_secrets_of(whole, snapshot["config"])
    return with_agent({**config, LINK: {"agent_id": str(agent["id"]), "version": version}}, whole)


async def steps_of(agent_id: str) -> list[dict[str, Any]]:
    """The steps that are linked to an agent, each with its ``workflow_name``."""
    return (await config_uses_dal.agents_and_steps_with({LINK: {"agent_id": agent_id}}))[1]


async def check_unused(agent_id: str) -> None:
    """Refuse to delete an agent that steps take their config from. Those on a version have it themselves."""
    names = [f"'{step['workflow_name']}: {step['name']}'" for step in await steps_of(agent_id) if follows(step["config"])]
    if names:
        more = f" and {len(names) - 5} more" if len(names) > 5 else ""
        raise WorkflowBuilderError(
            f"This agent is used by workflow steps: {', '.join(names[:5])}{more}. Choose another agent there, or make "
            "them copies, before you delete it.",
            status_code=409,
        )
