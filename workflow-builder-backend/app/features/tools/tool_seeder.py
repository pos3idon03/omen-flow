"""Seed built-in tools on application startup."""

import json
import uuid
from pathlib import Path
from typing import Any

from app.dal import tool_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)

_INSTRUCTIONS_DIR = Path(__file__).parent / "instructions"


def _load_builtin_tools() -> list[dict[str, Any]]:
    """Load built-in tool definitions from JSON files in the instructions folder."""
    tools: list[dict[str, Any]] = []
    for path in sorted(_INSTRUCTIONS_DIR.glob("*.json")):
        with path.open(encoding="utf-8") as f:
            tool = json.load(f)
        for key in ("instructions", "reference", "recipes"):
            if isinstance(tool.get(key), list):
                tool[key] = "\n".join(tool[key])
        if "instructions" not in tool:  # agents are told the reference only, people see and edit both
            tool["instructions"] = f"{tool['reference']}\n{tool['recipes']}"
        tools.append(tool)
    return sorted(tools, key=lambda t: t["source_tool"])


BUILTIN_TOOLS: list[dict[str, Any]] = _load_builtin_tools()

BUILTIN_BY_SOURCE: dict[str, dict[str, Any]] = {
    t["source_tool"]: t for t in BUILTIN_TOOLS if t.get("source_tool")
}


async def seed_builtin_tools() -> None:
    """Ensure all built-in tools exist in the database (idempotent)."""
    for tool_def in BUILTIN_TOOLS:
        await _seed_single_tool(tool_def)


_NON_DB_KEYS = frozenset({"summary", "reference", "recipes", "makes_files"})


async def _seed_single_tool(tool_def: dict[str, Any]) -> None:
    source = tool_def["source_tool"]
    existing = await tool_dal.find_by_source_tool(source)
    if existing:
        logger.debug("Built-in tool '%s' already exists, skipping seed", source)
        return

    data = {
        "id": str(uuid.uuid4()),
        "api_key": "",
        "url": "",
        "deep_agents": True,
        **{k: v for k, v in tool_def.items() if k not in _NON_DB_KEYS},
    }
    await tool_dal.create_tool(data)
    logger.info("Seeded built-in tool '%s'", tool_def["name"])
