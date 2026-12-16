"""The extra tools that a step of a plan gives its agent, for that step only.

The planner names them, and the app sends the plan back, so neither decides: the
server does (``allowed_tools``, and ``_suits`` for the agent). That is looked at when
the plan is made, when it is started or goes on, and again each time the agent of the
step is built. Only the id of a tool counts. Its name in a plan is for people.
"""

from collections import Counter
from collections.abc import Iterable
from typing import Any

from app.dal import tool_dal
from app.features.agents.tool_catalogue import app_name, entry_of
from app.features.approvals.without_reviewer import guarded_anywhere
from app.features.tools.loaders import google_maps
from app.graph.nodes.agent_node.modes import WITHOUT_TOOLS
from app.utils.errors import ToolNotAllowedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

# The built-in sources that only read, so that an agent that may only read can be given them. Others of
# their kind, as the file services, also have tools that write. A call can still carry words to the web.
ONLY_READ = frozenset({
    "searxng_search", "searxng_academic_search", "searxng_news_search", "searxng_image_search",
    "searxng_discussion_search", "crawl4ai", "markitdown_toolkit", google_maps.SOURCE,
})


async def allowed_tools(rows: list[dict[str, Any]] | None = None) -> list[dict[str, str]]:
    """The tools that a step may be given, as the planner is shown them: without keys and addresses.

    Their setting ``deep_agents`` is on, no agent or workflow node has a reviewer in front of them, and Google
    Maps has a key. Raises when that cannot be read. ``rows`` are all saved tools, when the caller has them.
    """
    if rows is None:
        rows = await tool_dal.list_tools()
    offered = [
        row for row in rows
        if row.get("deep_agents") and (row.get("source_tool") != google_maps.SOURCE or google_maps.has_key(row))
    ]
    guarded = guarded_anywhere(rows) if offered else set()
    return [{"id": str(row["id"]), **entry_of(row)} for row in offered if str(row["id"]) not in guarded]


def _suits(agent: dict[str, Any], tool: dict[str, str]) -> bool:
    """Whether an agent with these settings can use this tool: some modes use none, and who only reads gets what only reads."""
    if agent.get("execution_mode") in WITHOUT_TOOLS:
        return False
    return agent.get("capability") == "actionable" or tool["source_tool"] in ONLY_READ


def shown_to_the_planner(allowed: list[dict[str, str]]) -> list[dict[str, str]]:
    """These tools by their names. One whose name another one has too goes by its id, with the name before its description."""
    times = Counter(tool["name"] for tool in allowed)
    return [
        tool if times[tool["name"]] == 1
        else {**tool, "name": tool["id"], "description": f"{tool['name']}. {tool['description'] or ''}"}
        for tool in allowed
    ]


def settle_steps(plan: dict[str, Any], agents: list[dict[str, Any]], allowed: list[dict[str, str]]) -> None:
    """Number the steps from 1, and put the id and the name of each extra tool in the place of what the model said.

    What is unknown, not allowed, there twice, one of the agent's own or of no use to it is left out.
    ``agents`` have their own tools in ``skill_ids``.
    """
    known = {str(agent["id"]): agent for agent in agents}
    steps = plan.get("steps")
    for number, step in enumerate(steps if isinstance(steps, list) else [], 1):
        if not isinstance(step, dict):
            continue
        step["step_number"] = number
        agent = known.get(str(step.get("agent_id")), {})
        said = step.get("tools") or []
        said = said if isinstance(said, list) else [said]
        step["tools"] = [
            {"id": tool["id"], "name": tool["name"]} for tool in _tools_in(said, allowed)
            if tool["id"] not in agent.get("skill_ids", ()) and _suits(agent, tool)
        ]
        if dropped := len(said) - len(step["tools"]):
            logger.info("Extra tools of the planner left out: step=%d dropped=%d", number, dropped)


async def ensure_allowed(tool_ids: Iterable[str]) -> None:
    """``ToolNotAllowedError`` unless a step may be given each of these tools now."""
    wanted = set(tool_ids)
    if wanted and not wanted <= {tool["id"] for tool in await allowed_tools()}:
        raise ToolNotAllowedError()


async def config_for_step(agent_row: dict[str, Any], waits_for: dict[str, Any] | None) -> dict[str, Any]:
    """The config of a saved agent, as a copy, with the extra tools of the plan step that it works for, if any.

    ``waits_for`` is that step as the agent's run keeps it (see ``waiting_steps``). Every way to build the agent
    of a step comes through here. A tool that may not be given any more is left out. ``extra_skills`` names those
    that were added: what is remembered of them is not for this agent.
    """
    config = dict(agent_row.get("config") or {})
    skills = config.get("skills") or []
    own = skill_ids(skills)
    extra = [id for id in dict.fromkeys(tool["id"] for tool in _tools_of(waits_for)) if id not in own]
    if not extra:
        return config
    allowed = {tool["id"] for tool in await allowed_tools() if _suits(config, tool)}
    if refused := [id for id in extra if id not in allowed]:
        logger.warning(
            "Step %s of a plan runs without tools that it may not be given: run=%s tools=%s",
            waits_for["step_number"], waits_for["run_id"], ", ".join(refused),
        )
    given = [id for id in extra if id in allowed]
    return {**config, "skills": [*skills, *given], "extra_skills": given}


def skill_ids(skills: list[Any] | None) -> list[str]:
    """The ids of an agent's own tools, each saved as its id or as a whole entry."""
    return [str(skill.get("id", "")) if isinstance(skill, dict) else str(skill) for skill in skills or []]


def _tools_of(waits_for: dict[str, Any] | None) -> list[dict[str, str]]:
    """The extra tools of the step that waits. Records from before they held them name it only by its number."""
    if not waits_for:
        return []
    if "tools" in waits_for:
        return waits_for["tools"]
    steps = waits_for["plan"].get("steps", [])
    return next((s.get("tools") or [] for s in steps if s.get("step_number", 0) == waits_for["step_number"]), [])


def _tools_in(said: list[Any], allowed: list[dict[str, str]]) -> list[dict[str, str]]:
    """The allowed tools that the model means, each once: by id, name or source. What could be several is none."""
    found: dict[str, dict[str, str]] = {}
    for one in said:
        for text in (one.get("id"), one.get("name")) if isinstance(one, dict) else (one,):
            if not isinstance(text, str):
                continue
            name = app_name(text, allowed)
            tools = [t for t in allowed if t["id"] == text.strip()] or [t for t in allowed if t["name"] == name]
            if len(tools) == 1:
                found[tools[0]["id"]] = tools[0]
                break
    return list(found.values())
