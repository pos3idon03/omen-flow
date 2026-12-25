"""What an agent is configured to do, read once when its node is built."""

from dataclasses import dataclass, field
from typing import Any

from app.features.skills.for_agents import CONFIG_KEY
from app.features.workflow.llm_provider import makes_images, makes_videos
from app.models.agent_feedback import _SUMMARY_MAX_LEN
from app.models.nodes import PlanExecuteConfig
from app.models.prompt import prompt_of
from app.utils.config import capped_iterations, get_env_bool, get_env_int
from app.utils.logger import get_logger

from .solo_loop import DEFAULT_ATTEMPTS_TO_GO_ON, MAX_TOOL_ROUNDS

logger = get_logger(__name__)


@dataclass(frozen=True)
class AgentSettings:
    """The settings of one agent, with the defaults for what is not set."""

    node_name: str
    graph_name: str  # its name in the graph, the key of what others keep about it in the state
    workflow_id: str
    workflow_name: str
    dry_run: bool  # a run of the simulator: nothing really happens

    llm_config: dict[str, Any] = field(repr=False)  # holds the key
    makes_media: bool  # or of videos: it makes no text
    # It takes one text and answers with one image or video, and each call is paid: no tools, no knowledge, no second attempt.
    only_draws: bool = field(default=False, kw_only=True)
    pii_guard_config: dict[str, Any] | None

    prompt_data: dict[str, Any] = field(repr=False)
    strategy: str | None
    output_format: str
    capability: str
    template_ids: list[str]
    task_description: str = field(repr=False)  # from the prompt: what it does when nobody gives it another task

    skills: list[Any]  # its toolkits
    library_skills: list[Any]  # the ids of its skills from the library, see app/features/skills/for_agents.py
    tool_configs: dict[str, Any]
    skill_approval_configs: dict[str, dict[str, Any]]
    # The agent may answer without a tool: nothing forces, plans or checks the use of one.
    tools_optional: bool

    execution_mode: str
    max_plan_steps: int
    crew_config: dict[str, Any]
    debate_config: dict[str, Any]
    code_exec_config: dict[str, Any]
    deep_agent_config: dict[str, Any]

    max_iterations: int
    max_tool_rounds: int
    finish_after_rounds: int | None  # of tools: then it is told to finish, where the user can let it go on, see ``can_go_on``
    max_llm_retries: int
    max_context_messages: int
    tool_timeout: int
    max_tool_result_chars: int
    parallel_tool_calls: bool
    summary_max_len: int

    task_validation_enabled: bool
    max_task_retries: int

    @property
    def vendor_name(self) -> str:
        return self.llm_config.get("vendor_name") or ""

    @property
    def model_name(self) -> str:
        return self.llm_config.get("name") or ""


def of_this_agent(by_name: dict[str, Any], settings: AgentSettings) -> Any:
    """What stands for this agent in a part of the state. It can be there under either of its names."""
    return by_name.get(settings.graph_name) or by_name.get(settings.node_name)


def read_settings(config: dict[str, Any], llm_config: dict[str, Any]) -> AgentSettings:
    """The settings in ``config``, for an agent that uses the model of ``llm_config``."""
    prompt_data = prompt_of(config)
    skills = config.get("skills", [])
    node_name = config.get("node_name", "agent")
    execution_mode = config.get("execution_mode", "solo")
    dry_run = bool(config.get("_simulator_dry_run"))
    tools_optional = bool(config.get("tools_optional"))
    return AgentSettings(
        node_name=node_name,
        graph_name=config.get("graph_name", node_name),
        workflow_id=config.get("_workflow_id", ""),
        workflow_name=config.get("_workflow_name", ""),
        dry_run=dry_run,
        llm_config=llm_config,
        makes_media=makes_images(llm_config) or makes_videos(llm_config),
        pii_guard_config=config.get("pii_guard_config"),
        prompt_data=prompt_data,
        strategy=_strategy(config.get("strategy"), execution_mode, prompt_data, skills, node_name),
        output_format=config.get("output_format", "markdown"),
        capability=config.get("capability", "read_only"),
        template_ids=config.get("template_ids") or [],
        task_description=(prompt_data.get("task") or prompt_data.get("role") or node_name) if prompt_data else node_name,
        skills=skills,
        library_skills=config.get(CONFIG_KEY) or [],
        tool_configs=config.get("tool_configs", {}),
        skill_approval_configs=config.get("skill_approval_configs", {}),
        tools_optional=tools_optional,
        execution_mode=execution_mode,
        max_plan_steps=(config.get("plan_config") or {}).get("max_plan_steps") or PlanExecuteConfig().max_plan_steps,
        crew_config=config.get("crew_config") or {},
        debate_config=config.get("debate_config") or {},
        code_exec_config=(config.get("code_exec_config") or {}) | {"_simulator_dry_run": dry_run},
        deep_agent_config=config.get("deep_agent_config") or {},
        max_iterations=capped_iterations(config.get("max_iterations", 10)),
        max_tool_rounds=config.get("max_tool_rounds", MAX_TOOL_ROUNDS),
        finish_after_rounds=_number_of_rounds(config.get("finish_after_rounds")),
        max_llm_retries=config.get("max_llm_retries", DEFAULT_ATTEMPTS_TO_GO_ON),
        max_context_messages=config.get("max_context_messages", 10),
        tool_timeout=config.get("tool_timeout", 60),
        max_tool_result_chars=config.get("max_tool_result_chars", 50_000),
        parallel_tool_calls=config.get("parallel_tool_calls", True),
        summary_max_len=config.get("summary_max_len", _SUMMARY_MAX_LEN),
        task_validation_enabled=get_env_bool("TASK_VALIDATION_ENABLED", True) and not tools_optional,
        max_task_retries=get_env_int("TASK_VALIDATION_MAX_RETRIES", 1),
    )


def _number_of_rounds(asked: Any) -> int | None:
    """No editor checks this one, so what is no number of rounds counts as not set."""
    return asked if type(asked) is int and asked > 0 else None


def _strategy(
    chosen: str | None, execution_mode: str, prompt_data: dict[str, Any], skills: list[Any], node_name: str,
) -> str | None:
    """The strategy that was chosen. A solo agent without one gets the one that fits its task."""
    if chosen or execution_mode != "solo":
        return chosen
    from app.features.workflow.strategy_manager import auto_select_strategy
    sop_for_strategy = (prompt_data.get("task") or "") if prompt_data else ""
    strategy = auto_select_strategy(sop_for_strategy, has_tools=bool(skills))
    if strategy:
        logger.info("Auto-selected strategy '%s' for agent '%s'", strategy, node_name)
    return strategy
