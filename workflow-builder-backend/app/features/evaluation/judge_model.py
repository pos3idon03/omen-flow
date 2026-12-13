"""The model that judges: the system models in their order, each built like any other model of the app."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.settings import settings_manager
from app.features.workflow.agent_text import plain
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.utils.logger import get_logger

logger = get_logger(__name__)

NOT_CHECKED = "Not checked"  # how the reason begins when no judge gave a verdict


class NoJudgeError(Exception):
    """No system model answered."""


async def ask_judge(system: str, question: str, *, max_tokens: int, caller: str) -> AIMessage:
    """The first answer (JSON was asked for). Each model is asked at its own address, with its own key."""
    for row in await settings_manager.get_ordered_system_llm_configs():
        try:
            llm = init_chat_llm_from_db({**row, "temperature": 0.0, "max_tokens": max_tokens})
            return await llm.ainvoke(
                [SystemMessage(content=system), HumanMessage(content=question)],
                # Without the callbacks of the run: an agent's chat shows every answer that they report.
                config={"callbacks": []},
                response_format={"type": "json_object"},
            )
        except Exception as exc:
            logger.warning(
                "%s: system model %s/%s failed (%s)",
                caller, row.get("vendor_name"), row.get("name"), type(exc).__name__,
            )
    raise NoJudgeError()


def answer_text(answer: AIMessage) -> str:
    return plain(answer.content)


def usage_of(answer: AIMessage) -> dict[str, Any]:
    """Model name and token counts of an answer."""
    usage = answer.usage_metadata or {}
    prompt, completion = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    return {
        "model": str(answer.response_metadata.get("model_name") or ""),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": usage.get("total_tokens") or prompt + completion,
    }
