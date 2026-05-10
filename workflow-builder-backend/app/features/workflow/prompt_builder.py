"""Prompt template construction from Prompt model data."""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_SECTION_LABELS: dict[str, str] = {
    "role": "ROLE",
    "task": "EXECUTION PROTOCOL (SOP)",
    "constraints": "CONSTRAINTS",
    "structure": "OUTPUT STRUCTURE",
}

AGENT_SECTION_LABELS: dict[str, str] = {
    "role": "ROLE",
    "task": "EXECUTION PROTOCOL (SOP)",
    "constraints": "CONSTRAINTS",
    "structure": "OUTPUT STRUCTURE",
}

SUPERVISOR_SECTION_LABELS: dict[str, str] = {
    "role": "ROLE",
    "task": "OPERATING PRINCIPLES",
    "constraints": "CONSTRAINTS",
    "structure": "REQUIRED OUTPUT FIELDS",
    "examples": "PLANNING EXAMPLES",
}

CLARIFIER_SECTION_LABELS: dict[str, str] = {
    "role": "ROLE",
    "task": "OPERATING PROTOCOL",
    "constraints": "CONSTRAINTS",
    "structure": "OUTPUT STRUCTURE",
}

TOOL_RECOVERY_ADDENDUM = (
    "\n\n## Tool Error Recovery\n"
    "- If a tool call fails, analyze the error message carefully.\n"
    "- Adjust your arguments and retry the tool with corrected parameters.\n"
    "- If a tool is unavailable, explain what you attempted and why it failed.\n"
    "- Do NOT give up after a single failure — exhaust your retry budget first."
)

TOOL_USAGE_PROTOCOL = (
    "## Tool Usage Protocol\n"
    "1. THINK before acting: identify what tools you need and in what order.\n"
    "2. NEVER describe what you will do — DO it by calling the tool immediately.\n"
    "3. After each tool result, evaluate: did it succeed? Do I need to adjust?\n"
    "4. If a tool fails, read the error carefully, adjust parameters, and retry.\n"
    "5. Chain tools logically: search → analyze → act → verify → report.\n"
    "6. ALWAYS complete the full workflow. Do NOT stop at intermediate steps.\n"
    "7. If you have file-creation tools, you MUST provide a download link at the end.\n"
    "8. NEVER ask the user for confirmation before calling a tool — just execute it.\n"
    "9. If the task requires multiple tools, call them in sequence without pausing.\n"
    "10. Your goal is to COMPLETE the task autonomously, not to narrate your plan."
)


def build_tool_usage_protocol(has_tools: bool = True) -> str:
    """Return the tool usage protocol section when tools are available."""
    if not has_tools:
        return ""
    return TOOL_USAGE_PROTOCOL


def build_tool_registry(tool_metadata: list[dict[str, str]]) -> str:
    """Build a compact tool listing with name + one-line summary only.

    This goes into the system prompt so the LLM knows what tools exist
    without being overwhelmed by full instruction manuals.  Uses the
    ``summary`` field when available, falling back to ``description``.
    """
    if not tool_metadata:
        return ""

    lines: list[str] = []
    for meta in tool_metadata:
        name = meta.get("name", "").strip()
        summary = (meta.get("summary") or meta.get("description") or "").strip()
        if not name:
            continue
        lines.append(f"- **{name}**: {summary}")

    if not lines:
        return ""

    return "## Available Tools\n" + "\n".join(lines)


def build_tool_instructions(
    tool_metadata: list[dict[str, str]],
    source_names: set[str] | list[str] | None = None,
) -> str:
    """Build full instruction text for specific toolkits only.

    When *source_names* is provided, only toolkits whose ``source_tool``
    is in the set are included.  When ``None``, all toolkits with
    non-empty ``reference`` (or ``instructions``) are included.

    Prefers the ``reference`` field (API-only docs without workflow
    recipes) over the legacy ``instructions`` field.
    """
    if not tool_metadata:
        return ""

    filter_set = set(source_names) if source_names else None

    parts: list[str] = []
    for meta in tool_metadata:
        source = meta.get("source_tool", "").strip()
        if filter_set and source not in filter_set:
            continue

        name = meta.get("name", "").strip()
        ref = (meta.get("reference") or meta.get("instructions") or "").strip()
        if not ref:
            continue

        parts.append(f"### {name}\n{ref}")

    if not parts:
        return ""

    return "## Toolkit Reference\n\n" + "\n\n".join(parts) + TOOL_RECOVERY_ADDENDUM


def construct_prompt(
    prompt_data: dict[str, Any],
    section_labels: dict[str, str] | None = None,
) -> str:
    """Build a formatted prompt string from prompt fields.

    Expected keys: role, task, constraints, structure.
    Tool information is handled separately via ``build_tool_registry``
    and ``build_tool_instructions``.

    *section_labels* overrides the default markdown header for each field.
    Set a label to an empty string to skip that section entirely.
    """
    labels = {**DEFAULT_SECTION_LABELS, **(section_labels or {})}

    parts: list[str] = []
    _append_section(parts, labels.get("role", ""), prompt_data.get("role", ""))
    _append_section(parts, labels.get("task", ""), prompt_data.get("task", ""))
    _append_section(parts, labels.get("constraints", ""), prompt_data.get("constraints", ""))
    _append_section(parts, labels.get("structure", ""), prompt_data.get("structure", ""))
    _append_section(parts, labels.get("examples", ""), prompt_data.get("examples", ""))

    return "\n\n".join(parts)


def _append_section(parts: list[str], label: str, value: str) -> None:
    if not label or not value or not value.strip():
        return
    parts.append(f"# {label}\n{value.strip()}")


def construct_prompt_with_strategy(
    prompt_data: dict[str, Any],
    section_labels: dict[str, str] | None = None,
    strategy: str | None = None,
) -> str:
    """Build a formatted prompt and optionally apply a reasoning strategy."""
    base = construct_prompt(prompt_data, section_labels=section_labels)
    if strategy:
        from app.features.workflow.strategy_manager import apply_strategy
        return apply_strategy(base, strategy)
    return base


_OUTPUT_FORMAT_DIRECTIVES: dict[str, str] = {
    "json": "You MUST format your final response as valid JSON.",
    "markdown": "You MUST format your final response using Markdown.",
}

_CAPABILITY_DIRECTIVES: dict[str, str] = {
    "read_only": (
        "You are in READ-ONLY mode. You may only read, retrieve, and analyze data. "
        "Do NOT perform any write, create, update, delete, or destructive actions "
        "even if you have tools that could do so."
    ),
}

_VERBOSITY_DIRECTIVE = (
    "NEVER include raw JSON, raw extracted document text, or verbatim tool output "
    "in your final response. Summarize and restructure tool results into clear, "
    "human-readable Markdown with headings (##, ###), bullet lists, and bold text. "
    "Keep your response concise and well-organized. "
    "ALWAYS preserve source URLs and reference links from search tool results — "
    "include them as inline Markdown links (e.g. [Title](url)) or in a Sources "
    "section at the end of your response. "
    "NEVER generate fake download links, file references, or sandbox URIs "
    "(e.g. sandbox:/, file://, or invented URLs). Only include real URLs "
    "returned by your tools."
)


def build_config_directives(
    output_format: str = "text",
    capability: str = "read_only",
) -> str:
    """Build a runtime directives section from agent config values.

    Always includes the verbosity/Markdown guardrail directive.
    """
    parts: list[str] = []

    fmt_directive = _OUTPUT_FORMAT_DIRECTIVES.get(output_format)
    if fmt_directive:
        parts.append(f"- {fmt_directive}")
    else:
        parts.append(
            "- You MUST format your final response using clean Markdown "
            "(headings, bullet lists, bold/italic)."
        )

    parts.append(f"- {_VERBOSITY_DIRECTIVE}")

    cap_directive = _CAPABILITY_DIRECTIVES.get(capability)
    if cap_directive:
        parts.append(f"- {cap_directive}")

    return "## Runtime Directives\n" + "\n".join(parts)


def build_date_context(*, include_tavily_time_sensitive_guidance: bool = True) -> str:
    """Return a prompt section with the current date and optional Tavily date hints.

    Optional Tavily time-window hints apply only where tools run (e.g. agent
    nodes). The supervisor always passes *False* so its prompt stays date-only
    with no tool-specific instructions.
    """
    now = datetime.now(UTC)
    formatted = now.strftime("%A, %B %d, %Y")
    yesterday = (now - timedelta(days=1)).strftime("%B %d, %Y")
    yesterday_iso = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    today_iso = now.strftime("%Y-%m-%d")
    week_ago = (now - timedelta(days=7)).strftime("%B %d, %Y")
    base = (
        f"## Current Date/Time\n"
        f"Today is {formatted} (UTC).\n"
        f"- \"yesterday\" = {yesterday}\n"
        f"- \"last week\" = {week_ago} to {yesterday}\n"
    )

    if not include_tavily_time_sensitive_guidance:
        return base

    return base + (
        f"\n### Time-Sensitive Search Guidance\n"
        f"When using tavily_search for recent or time-sensitive queries:\n"
        f"- Set `time_range` to narrow results: \"day\", \"week\", \"month\", or \"year\".\n"
        f"- For \"today\" or \"latest\" queries, use time_range=\"day\" and include "
        f"today's date ({today_iso}) in the query.\n"
        f"- For \"this week\" queries, use time_range=\"week\".\n"
        f"- For explicit date ranges, add start_date={yesterday_iso} or similar "
        f"ISO-8601 dates to the query terms.\n"
    )


def construct_prompt_with_variables(
    prompt_data: dict[str, Any],
    variables: dict[str, str] | None = None,
    section_labels: dict[str, str] | None = None,
) -> str:
    """Build a prompt and replace ``{{variable}}`` placeholders."""
    text = construct_prompt(prompt_data, section_labels=section_labels)
    if variables:
        for key, val in variables.items():
            text = text.replace(f"{{{{{key}}}}}", str(val))
    return text
