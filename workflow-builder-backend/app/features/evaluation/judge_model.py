"""The model that judges: the system models in their order, each built like any other model of the app."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.settings import settings_manager
from app.features.workflow.agent_text import plain
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.utils.errors import PIIDetectedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

NOT_CHECKED = "Not checked"  # how the reason begins when no judge gave a verdict


class NoJudgeError(Exception):
    """No system model answered."""


async def ask_judge(
    system: str, question: str, *, max_tokens: int, caller: str, pii_guard_config: dict[str, Any] | None,
) -> AIMessage:
    """The first answer. JSON was asked for.

    Each model is asked at its own address, with its own key. ``pii_guard_config`` is that of the run it judges.
    Raises ``PIIDetectedError`` when it blocks the question.
    """
    for row in await settings_manager.get_ordered_system_llm_configs():
        try:
            llm = init_chat_llm_from_db({**row, "temperature": 0.0, "max_tokens": max_tokens}, pii_guard_config)
            return await llm.ainvoke(
                [SystemMessage(content=system), HumanMessage(content=question)],
                # Without the callbacks of the run: an agent's chat shows every answer that they report.
                config={"callbacks": []},
                response_format={"type": "json_object"},
            )
        except PIIDetectedError:  # the next one has the same guard
            raise
        except Exception as exc:
            logger.warning(
                "%s: system model %s/%s failed (%s)",
                caller, row.get("vendor_name"), row.get("name"), type(exc).__name__,
            )
    raise NoJudgeError()


def answer_text(answer: AIMessage) -> str:
    return plain(answer.content)
