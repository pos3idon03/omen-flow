"""TransformerNode: data mapping and restructuring between formats."""

import json
from typing import Any, Callable

from langchain_core.messages import AIMessage

from app.features import code_steps
from app.features.workflow.agent_text import is_note, retrieved_text
from app.graph.state import WorkflowState
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def create_transformer_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that transforms data between formats."""
    node_name = config.get("node_name", "transformer")
    transform_type = config.get("transform_type", "json")

    async def transformer_node(state: WorkflowState) -> dict[str, Any]:
        messages = state.get("messages", [])
        last_content = _get_last_content(messages)

        if transform_type == "code":
            transformed, outcome = await _run_code_step(config, node_name, last_content)
            return {
                "messages": [AIMessage(content=transformed, additional_kwargs={"agent": node_name})],
                "actions": [f"{node_name}:{outcome}:code"],
            }
        if transform_type == "json":
            transformed = transform_to_json(last_content)
        elif transform_type == "list":
            transformed = transform_to_list(last_content)
        elif transform_type == "markdown":
            transformed = transform_to_markdown(last_content)
        else:
            transformed = last_content

        return {
            "messages": [AIMessage(content=transformed, additional_kwargs={"agent": node_name})],
            "actions": [f"{node_name}:transformed:{transform_type}"],
        }

    return transformer_node


async def _run_code_step(config: dict[str, Any], node_name: str, content: str) -> tuple[str, str]:
    """Run the approved code on what the step before said. Returns the text for the flow and what happened."""
    code = config.get("code") or ""
    if not code or code_steps.code_hash(code) != config.get("approved_code_hash"):
        return (
            f"Step '{node_name}' did not run: its code changed since it was last approved. "
            "Test and approve it in the workflow editor."
        ), "not_approved"
    result = await code_steps.run_code(code, code_steps.parse_input(content))
    if not result.ok:
        logger.info("Code step '%s' failed: %s", node_name, result.error)
        return f"Step '{node_name}' could not run: {result.error}", "failed"
    return code_steps.format_output(result.output), "transformed"


def _get_last_content(messages: list) -> str:
    for index in range(len(messages) - 1, -1, -1):
        msg = messages[index]
        if isinstance(msg, AIMessage) and is_note(msg):
            continue
        content = getattr(msg, "content", None)
        if content and isinstance(content, str) and content.strip():
            found = retrieved_text(messages, index)
            return content if found is None else found
    return ""


def transform_to_json(content: str) -> str:
    """Attempt to parse content as JSON; wrap in a JSON object if it fails."""
    try:
        parsed = json.loads(content)
        return json.dumps(parsed, indent=2)
    except (json.JSONDecodeError, TypeError):
        return json.dumps({"text": content}, indent=2)


def transform_to_list(content: str) -> str:
    """Convert content into a bullet-point list, splitting on newlines or sentences."""
    lines = [line.strip() for line in content.split("\n") if line.strip()]
    if len(lines) <= 1:
        lines = [s.strip() for s in content.split(". ") if s.strip()]
    return "\n".join(f"- {line}" for line in lines)


def transform_to_markdown(content: str) -> str:
    """Wrap content in a basic markdown structure."""
    try:
        data = json.loads(content)
        parts = [f"## {k}\n\n{v}" for k, v in data.items() if isinstance(v, str)]
        if parts:
            return "\n\n".join(parts)
    except (json.JSONDecodeError, TypeError, AttributeError):
        pass
    return f"## Output\n\n{content}"
