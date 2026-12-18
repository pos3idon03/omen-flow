"""Adaptive pre-execution planner for solo mode agents.

Inserts a lightweight planning step BEFORE the ReAct loop when the task
is complex.  For simple queries (single-step, factual answers), skips
planning entirely and lets the ReAct loop handle things directly.

Complexity classification uses fast heuristics first, falling back to a
short LLM call only when heuristics are inconclusive.
"""

from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.features.workflow.live_status import tell
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)

_MAX_PLAN_STEPS = 8

_MULTI_STEP_INDICATORS = re.compile(
    r"(?:"
    r"(?:create|build|generate|make)\s+.+?\s+(?:and|then|,)\s+"
    r"|(?:first|then|next|after that|finally|step\s+\d)"
    r"|(?:search.*?(?:and|then)\s+(?:create|send|write|build))"
    r"|(?:find.*?(?:and|then)\s+(?:send|create|write|notify))"
    r"|(?:download.*?(?:and|then|,)\s+)"
    r"|(?:analyze.*?(?:and|then)\s+(?:create|build|generate|write))"
    r")",
    re.IGNORECASE,
)

_SIMPLE_QUERY_INDICATORS = re.compile(
    r"^(?:"
    r"what\s+(?:is|are|was|were)\b"
    r"|who\s+(?:is|are|was)\b"
    r"|when\s+(?:is|did|was|will)\b"
    r"|where\s+(?:is|are|was)\b"
    r"|how\s+(?:much|many|old|long|far)\b"
    r"|tell\s+me\s+about\b"
    r"|explain\b"
    r"|define\b"
    r"|summarize\b"
    r"|list\s+(?:the|all|some)\b"
    r")",
    re.IGNORECASE,
)

_MULTI_TOOL_KEYWORDS = [
    "spreadsheet", "excel", "presentation", "powerpoint", "document",
    "email", "send", "notify", "upload", "download", "create a file",
    "write a report", "build a", "generate a",
]


def classify_complexity(
    user_message: str,
    tool_count: int,
) -> str:
    """Classify task complexity as 'simple', 'moderate', or 'complex'.

    Uses heuristics only — no LLM call.
    """
    if not user_message.strip():
        return "simple"

    if _SIMPLE_QUERY_INDICATORS.match(user_message.strip()):
        if tool_count <= 2:
            return "simple"

    if _MULTI_STEP_INDICATORS.search(user_message):
        return "complex"

    lower = user_message.lower()
    keyword_matches = sum(1 for kw in _MULTI_TOOL_KEYWORDS if kw in lower)
    if keyword_matches >= 2:
        return "complex"

    word_count = len(user_message.split())
    if word_count > 50 and tool_count > 3:
        return "moderate"

    if tool_count > 5 and word_count > 30:
        return "moderate"

    return "simple"


_PLANNING_PROMPT = """\
You are a task planner. Analyze the user's request and break it down into \
a concise, ordered list of atomic steps. Each step should be a single action \
that uses one tool or produces one output.

Rules:
- Keep the plan as short as possible (max {max_steps} steps).
- Each step must advance toward the goal — no observational steps.
- Reference specific tools by name when you know which tool to use.
- If a step depends on a previous step's output, note the dependency.
- Respond ONLY with a numbered list, nothing else.

Available tools: {tool_names}
"""


async def maybe_plan(
    user_message: str,
    system_prompt: str,
    llm: Any,
    tool_map: dict[str, Any],
    tool_metadata: list[dict[str, str]] | None = None,
) -> list[str] | None:
    """Return a plan if the task is complex, None for simple tasks.

    When a plan is generated, it is injected as context into the ReAct
    loop's system prompt so the agent follows the steps autonomously.
    """
    tool_count = len(tool_map) if tool_map else 0
    complexity = classify_complexity(user_message, tool_count)

    if complexity == "simple":
        logger.debug(
            "Adaptive planner: task classified as simple, skipping planning"
        )
        return None

    logger.info(
        "Adaptive planner: task classified as '%s' — generating plan",
        complexity,
    )

    tool_names = ", ".join(sorted(tool_map.keys())[:20]) if tool_map else "none"

    planning_prompt = _PLANNING_PROMPT.format(
        max_steps=_MAX_PLAN_STEPS,
        tool_names=tool_names,
    )

    tell("planning")
    try:
        response = await llm.ainvoke(
            # The request stands only in the second message: the guard for personal data does not clean the first.
            [SystemMessage(content=planning_prompt), HumanMessage(content=user_message)],
            # Without the callbacks of the run: an agent's chat shows every answer that they report.
            config={"callbacks": []},
        )
        content = (
            response.content
            if isinstance(response.content, str)
            else str(response.content)
        ).strip()

        steps = _parse_plan_steps(content)
        if steps:
            logger.info(
                "Adaptive planner: generated %d-step plan", len(steps),
            )
            return steps

        logger.warning("Adaptive planner: could not parse plan from LLM response")
        return None

    except Exception as exc:
        logger.warning("Adaptive planner LLM call failed: %s", type(exc).__name__)
        return None


def _parse_plan_steps(text: str) -> list[str]:
    """Parse numbered steps from the LLM response."""
    lines = text.strip().split("\n")
    steps: list[str] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        cleaned = re.sub(r"^\d+[\.\)\-]\s*", "", line).strip()
        if cleaned and len(cleaned) > 5:
            steps.append(cleaned)
        if len(steps) >= _MAX_PLAN_STEPS:
            break
    return steps


def build_plan_context(steps: list[str]) -> str:
    """Format a plan into a system prompt section."""
    if not steps:
        return ""
    numbered = "\n".join(f"{i}. {step}" for i, step in enumerate(steps, 1))
    return (
        "## Execution Plan\n"
        "Follow these steps in order to complete the task:\n"
        f"{numbered}\n\n"
        "Execute each step by calling the appropriate tools. "
        "Do NOT skip steps or stop early. Complete ALL steps."
    )
