"""The tools that an agent has in each run, who must approve them, and how its model gets them."""

import functools
from dataclasses import dataclass, field
from typing import Any, Callable

from app.features.simulator.mock_tool_provider import wrap_tools_for_dry_run
from app.features.skills.for_agents import load_skills
from app.features.skills.package import SkillPackage
from app.utils.llm_compat import VendorAdapter

from .llm_setup import load_tools_and_instructions
from .reviewed_tool import review_tool
from .settings import AgentSettings
from .tool_execution import build_guard_lookup


@dataclass(frozen=True)
class AgentTools:
    """The tools of one agent. What only one run has is in ``run_tools``."""

    tools: list[Any]
    instructions: list[str]
    metadata: list[dict[str, Any]]
    skill_ids: dict[str, str]  # tool name -> the skill that it belongs to
    missing: list[tuple[str, str]]  # the source and the name of each toolkit that could not be loaded
    guard_configs: dict[str, dict[str, Any]]  # tool name -> who must approve its calls
    # A toolkit of these that was not loaded has no names, so nothing above guards its tools: it must not come back later.
    reviewed_sources: set[str | None]
    deep_review: Callable  # ``review_tool`` with the guards of a deep agent, which has more of them
    dry_run: bool
    library: list[SkillPackage] = field(default_factory=list)  # its skills, which ``read_skill`` reads in each run
    reuse: dict[str, Any] = field(default_factory=dict, repr=False)  # the loaded tools that are the same for everybody

    @property
    def per_user(self) -> bool:
        """Whether a tool signs in with the account of each person, so each run needs its own of it."""
        return any(m.get("per_user") for m in self.metadata)

    def usable(self, tools: list[Any], source: str = "") -> list[Any]:
        """These tools, or in a run of the simulator their mocks. No tool may reach the model another way."""
        return _usable(tools, self.metadata, self.dry_run, source)


def _usable(tools: list[Any], metadata: list[dict[str, Any]], dry_run: bool, source: str = "") -> list[Any]:
    if not dry_run:
        return tools
    sources = {name: m.get("source_tool", "") for m in metadata for name in m.get("tool_names", [])}
    return wrap_tools_for_dry_run(tools, {getattr(t, "name", ""): source for t in tools} if source else sources)


def _label(source: str) -> str:
    return source.replace("_toolkit", "").replace("_", " ").title()


def _missing(metadata: list[dict[str, Any]], failed_sources: list[str]) -> list[tuple[str, str]]:
    """Not those that lack a setting: the list of the tools in the prompt says so, and why. Nor those that are only text."""
    named = [
        (m.get("source_tool") or "", m.get("name") or _label(m.get("source_tool") or "")) for m in metadata
        if not m.get("tool_names") and not m.get("not_configured") and not m.get("has_no_loader")
    ]
    sources = {source for source, _ in named}
    return named + [(source, _label(source)) for source in failed_sources if source not in sources]


async def load_agent_tools(
    settings: AgentSettings, *, user_id: str, reuse: dict[str, Any] | None = None,
) -> AgentTools:
    """``user_id``: whom the run acts for. Without one, a tool that signs in per person is not configured.

    ``reuse``: the ``reuse`` of the tools of the same agent, whose shared tools are then not loaded again.
    """
    reuse = {} if reuse is None else reuse
    tools, instructions, metadata, skill_ids, failed_sources = await load_tools_and_instructions(
        settings.skills, workflow_id=settings.workflow_id, node_name=settings.node_name, user_id=user_id, reuse=reuse,
    )
    # A mock does nothing, so nobody has to approve it.
    approvals = {} if settings.dry_run else settings.skill_approval_configs
    guard_configs = build_guard_lookup(approvals, skill_ids, metadata)

    # The deep agent's own list holds tool names or skill ids. A skill in it is guarded like any other.
    interrupt_tools = (not settings.dry_run and settings.deep_agent_config.get("interrupt_tools")) or []
    reviewed = {i for i, guard in (approvals or {}).items() if guard and guard.get("enabled")} | set(interrupt_tools)
    return AgentTools(
        tools=_usable(tools, metadata, settings.dry_run),
        instructions=instructions,
        metadata=metadata,
        skill_ids=skill_ids,
        missing=[] if settings.dry_run else _missing(metadata, failed_sources),
        guard_configs=guard_configs,
        reviewed_sources={m.get("source_tool") for m in metadata if m.get("tool_id") in reviewed},
        deep_review=functools.partial(
            review_tool,
            guard_configs=build_guard_lookup(
                {skill_id: {"enabled": True} for skill_id in interrupt_tools}, skill_ids, metadata,
            ) | guard_configs,
            always=interrupt_tools,
            node_name=settings.node_name,
        ),
        dry_run=settings.dry_run,
        library=await load_skills(settings.library_skills),
        reuse=reuse,
    )


@dataclass(frozen=True)
class BoundModel:
    # Not in the repr: some models show their key in it.
    llm_with_tools: Any = field(repr=False)  # for the first call, which may have to use a tool
    llm_followup: Any = field(repr=False)  # for the calls after it
    tool_map: dict[str, Any]


@dataclass(frozen=True)
class AgentModel:
    """The model of an agent, and how it gets tools."""

    llm: Any = field(repr=False)  # some models show their key in it
    adapter: VendorAdapter
    must_call: bool  # its first call has to use a tool

    def bind(self, tools: list[Any]) -> BoundModel:
        if not tools or self.llm is None:
            return BoundModel(self.llm, self.llm, {})
        followup = self.adapter.bind_tools(self.llm, tools)
        with_tools = self.adapter.bind_tools(self.llm, tools, must_call=True) if self.must_call else followup
        return BoundModel(with_tools, followup, {t.name: t for t in tools})
