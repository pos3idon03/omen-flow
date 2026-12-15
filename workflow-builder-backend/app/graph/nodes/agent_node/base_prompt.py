"""The part of an agent's system prompt that is the same in each run."""

from typing import Any

from app.features.workflow.prompt_builder import (
    AGENT_SECTION_LABELS,
    build_config_directives,
    build_tool_instructions,
    build_tool_registry,
    build_tool_usage_protocol,
    construct_prompt_with_strategy,
)

from .settings import AgentSettings


def with_section(prompt: str, section: str) -> str:
    """This prompt with one more section at its end, if there is any."""
    if not section:
        return prompt
    return f"{prompt}\n\n{section}" if prompt else section


def build_base_prompt(settings: AgentSettings, tool_metadata: list[dict[str, Any]], relevant_sources: set[str]) -> str:
    # Layer 1: Core identity prompt (role, SOP, constraints, output structure)
    prompt = construct_prompt_with_strategy(
        settings.prompt_data or {}, section_labels=AGENT_SECTION_LABELS, strategy=settings.strategy,
    )
    for layer in (
        # Layer 2: Compact tool registry (name + one-line summary)
        build_tool_registry(tool_metadata),
        # Layer 3: Pre-flight focused tool instructions for predicted toolkits
        build_tool_instructions(tool_metadata, relevant_sources),
        build_config_directives(output_format=settings.output_format, capability=settings.capability),
        # Layer 5: Tool usage protocol — teaches the LLM to act autonomously
        build_tool_usage_protocol(has_tools=bool(tool_metadata)),
    ):
        if layer:
            prompt = f"{prompt.rstrip()}\n\n{layer}" if prompt else layer
    return prompt
