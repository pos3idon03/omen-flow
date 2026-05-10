"""Recovery-nudge builder for permanent tool failures.

When an agent hits the permanent-failure threshold for a tool, instead of
immediately escalating to a human we inject a structured recovery message
back into the conversation.  The message explains what went wrong, surfaces
the tool's schema/description, lists sibling tools from the same
integration, and instructs the LLM to replan.
"""

from __future__ import annotations

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

_MAX_RECOVERY_ATTEMPTS = 2

_CATEGORY_GUIDANCE: dict[str, str] = {
    "invalid_args": (
        "The tool rejected your arguments.  Read the parameter schema below "
        "carefully and call the tool again with corrected values."
    ),
    "auth_failure": (
        "Authentication failed — retrying with the same credentials will not "
        "help.  Use a different tool or approach to accomplish the task."
    ),
    "not_found": (
        "The requested resource was not found.  Verify identifiers or use a "
        "different tool to achieve the same goal."
    ),
    "browser_invalid_target": (
        "The browser target was invalid.  Take a fresh snapshot and retry "
        "with refs from the latest page state."
    ),
}

_DEFAULT_GUIDANCE = (
    "The tool has failed repeatedly.  Try a different approach: adjust "
    "your parameters, use an alternative tool from the same integration, "
    "or break the task into smaller steps."
)


def find_sibling_tools(
    tool_name: str,
    tool_map: dict[str, Any],
) -> list[tuple[str, str]]:
    """Return ``[(name, description)]`` for tools sharing the same prefix.

    Tools are grouped by the first ``_``-delimited segment of their name
    (e.g. ``excel_create_workbook`` and ``excel_edit_cells`` share prefix
    ``excel``).  The failed tool itself is excluded from the results.
    """
    parts = tool_name.split("_", 1)
    prefix = parts[0] if parts else ""
    if not prefix:
        return []

    siblings: list[tuple[str, str]] = []
    for name, tool in tool_map.items():
        if name == tool_name:
            continue
        if name.split("_", 1)[0] == prefix:
            desc = getattr(tool, "description", "") or ""
            siblings.append((name, desc[:200]))
    return siblings


def _extract_tool_schema_summary(tool: Any) -> str:
    """Build a human-readable summary of a tool's accepted parameters."""
    lines: list[str] = []
    desc = getattr(tool, "description", "")
    if desc:
        lines.append(f"Description: {desc}")

    schema = getattr(tool, "args_schema", None)
    if schema is None:
        return "\n".join(lines) if lines else "(no schema available)"

    try:
        json_schema = schema.model_json_schema()
    except Exception:
        return "\n".join(lines) if lines else "(schema unavailable)"

    props = json_schema.get("properties", {})
    required = set(json_schema.get("required", []))
    if not props:
        return "\n".join(lines) if lines else "(no parameters)"

    lines.append("Parameters:")
    for pname, pinfo in props.items():
        req_tag = " [required]" if pname in required else ""
        ptype = pinfo.get("type", "any")
        pdesc = pinfo.get("description", "")
        lines.append(f"  - {pname} ({ptype}{req_tag}): {pdesc}")

    return "\n".join(lines)


def build_early_recovery_hint(
    tool_name: str,
    error_content: str,
    past_lessons: str,
) -> str:
    """Build a lightweight hint for the first permanent failure of a tool.

    Unlike ``build_recovery_prompt`` (used after the 3rd failure), this
    provides only the past lessons without the full schema dump or sibling
    tool listing.  The goal is to steer the LLM toward a known fix early
    without the overhead of a full recovery prompt.
    """
    return (
        f"## Early Recovery Hint — `{tool_name}`\n\n"
        f"The tool `{tool_name}` returned a permanent error:\n"
        f"{error_content[:500]}\n\n"
        "### Past Lessons\n"
        "The following insights were learned from previous runs involving "
        "this tool. Apply them to fix the issue before retrying:\n"
        f"{past_lessons}\n\n"
        "Adjust your approach accordingly and retry."
    )


def build_recovery_prompt(
    tool_name: str,
    error_content: str,
    error_category: str,
    tool_map: dict[str, Any],
    past_lessons: str = "",
    tool_instructions: str = "",
) -> str:
    """Build a structured recovery message for the LLM.

    The prompt includes:
    * what tool failed and the error details
    * category-specific guidance (fix params vs switch tools)
    * the failed tool's parameter schema
    * tool usage guide (when ``tool_instructions`` is provided)
    * sibling tools from the same integration
    * past lessons from tool memory (when available)
    * an explicit instruction to replan
    """
    guidance = _CATEGORY_GUIDANCE.get(error_category, _DEFAULT_GUIDANCE)

    sections: list[str] = [
        "## Tool Failure Recovery",
        "",
        f"**Tool `{tool_name}` has failed repeatedly.**",
        "",
        f"**Error:** {error_content}",
        f"**Category:** {error_category or 'unknown'}",
        "",
        f"**Guidance:** {guidance}",
    ]

    tool = tool_map.get(tool_name)
    if tool is not None:
        schema_summary = _extract_tool_schema_summary(tool)
        sections.extend([
            "",
            f"### `{tool_name}` schema",
            schema_summary,
        ])

    if tool_instructions.strip():
        sections.extend([
            "",
            "### Tool Usage Guide",
            "The following documentation describes how to use this tool "
            "correctly. Follow it to fix the issue:",
            tool_instructions[:2000],
        ])

    siblings = find_sibling_tools(tool_name, tool_map)
    if siblings:
        sections.extend(["", "### Alternative tools from the same integration"])
        for sname, sdesc in siblings:
            sections.append(f"- **{sname}**: {sdesc}" if sdesc else f"- **{sname}**")

    if past_lessons.strip():
        sections.extend([
            "",
            "### Past Lessons",
            "The following insights were learned from previous runs involving "
            "this tool. Use them to fix the current issue:",
            past_lessons,
        ])

    from app.utils.tool_usage_memory import get_examples
    successful = get_examples("", [tool_name], max_examples=1)
    if successful:
        ex = successful[0]
        args_str = ", ".join(f'{k}="{v}"' for k, v in ex["args"].items())
        sections.extend([
            "",
            "### Prior Successful Call",
            f"This tool has succeeded before with: `{tool_name}({args_str})`",
            "Use this as a reference for correct parameter format.",
        ])

    sections.extend([
        "",
        "### What to do now",
        "1. If the error is about invalid parameters, re-read the schema "
        "above and call the tool with corrected arguments.",
        "2. If the tool cannot succeed (auth, missing resource), use one of "
        "the alternative tools listed above or take a completely different "
        "approach to complete the task.",
        "3. Do NOT repeat the same failing call. You MUST change your approach.",
    ])

    return "\n".join(sections)
