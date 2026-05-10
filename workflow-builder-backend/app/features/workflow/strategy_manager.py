"""Load and apply reasoning strategies to system prompts."""

import json
from pathlib import Path
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

_STRATEGIES_DIR = Path(__file__).parent / "strategies"

_cache: dict[str, dict[str, Any]] | None = None


def _load_all() -> dict[str, dict[str, Any]]:
    global _cache
    if _cache is not None:
        return _cache

    strategies: dict[str, dict[str, Any]] = {}
    for path in sorted(_STRATEGIES_DIR.glob("*.json")):
        try:
            with path.open(encoding="utf-8") as f:
                data = json.load(f)
            key = data.get("name", path.stem)
            strategies[key] = data
        except Exception as exc:
            logger.warning("Failed to load strategy '%s': %s", path.name, exc)

    _cache = strategies
    logger.info("Loaded %d reasoning strategies", len(strategies))
    return strategies


def list_strategies() -> list[dict[str, Any]]:
    """Return all bundled strategies as a list of dicts."""
    return list(_load_all().values())


def get_strategy(name: str) -> dict[str, Any] | None:
    """Return a single strategy by name, or None if not found."""
    return _load_all().get(name)


def apply_strategy(system_prompt: str, strategy_name: str) -> str:
    """Append the strategy's reasoning instructions to the system prompt.

    Returns the prompt unchanged when *strategy_name* is ``None``,
    empty, or ``"standard"``.
    """
    if not strategy_name or strategy_name == "standard":
        return system_prompt

    strategy = get_strategy(strategy_name)
    if not strategy:
        logger.warning("Unknown strategy '%s', returning prompt unchanged", strategy_name)
        return system_prompt

    suffix = strategy.get("prompt", "")
    if not suffix:
        return system_prompt

    return f"{system_prompt}\n\n# REASONING STRATEGY\n{suffix}"


# ---------------------------------------------------------------------------
# Auto-strategy selection based on task classification
# ---------------------------------------------------------------------------

import re as _re

_RESEARCH_PATTERNS = _re.compile(
    r"\b(?:research|analyze|compare|evaluate|assess|review|investigate|study|"
    r"summarize|find\s+(?:information|data|articles)|what\s+(?:is|are)\b|"
    r"explain|describe|list\s+(?:the|all))\b",
    _re.IGNORECASE,
)

_CREATION_PATTERNS = _re.compile(
    r"\b(?:create|build|generate|make|write|compose|draft|design|"
    r"prepare|produce|develop|set\s+up|configure)\b",
    _re.IGNORECASE,
)

_MULTI_STEP_PATTERNS = _re.compile(
    r"(?:"
    r"(?:and\s+then|then\s+(?:send|create|build|write))"
    r"|(?:first.*?then)"
    r"|(?:after\s+(?:that|this))"
    r"|(?:step\s+\d)"
    r"|(?:,\s*(?:then|and)\s+(?:send|create|write|build|generate))"
    r")",
    _re.IGNORECASE,
)


def auto_select_strategy(
    sop_text: str,
    user_message: str = "",
    has_tools: bool = True,
) -> str | None:
    """Auto-select a reasoning strategy based on task characteristics.

    Returns a strategy name or None if 'standard' (no strategy) is best.
    Only applies when no explicit strategy is configured.

    Selection logic:
    - Research/analysis tasks -> 'cot' (structured reasoning)
    - Multi-step creation tasks -> 'self-refine' (iterative improvement)
    - Ambiguous/complex requests -> 'reflexion' (self-critique)
    - Simple tasks -> None (no strategy overhead)
    """
    combined = f"{sop_text} {user_message}".strip()
    if not combined:
        return None

    is_research = bool(_RESEARCH_PATTERNS.search(combined))
    is_creation = bool(_CREATION_PATTERNS.search(combined))
    is_multi_step = bool(_MULTI_STEP_PATTERNS.search(combined))

    if is_multi_step and is_creation:
        return "self-refine"

    if is_research and not is_creation:
        return "cot"

    if is_creation and is_research:
        return "reflexion"

    if is_creation and has_tools:
        return "self-refine"

    word_count = len(combined.split())
    if word_count > 80:
        return "cot"

    return None
