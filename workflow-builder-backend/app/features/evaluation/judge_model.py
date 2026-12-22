"""The model that judges: the system models in their order, each built like any other model of the app."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.llm_vendor.pricing_manager import output_limit
from app.features.settings import settings_manager
from app.features.workflow.agent_text import plain, was_cut_off
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.utils.errors import PIIDetectedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Of an answer, and of what the model thinks before it: a judge that thinks would else be cut off without a verdict.
_MOST_TOKENS = 4096
NOT_CHECKED = "Not checked"  # how the reason begins when no judge gave a verdict


class NoJudgeError(Exception):
    """No system model answered."""


def _limit_for(row: dict[str, Any]) -> int:
    """``_MOST_TOKENS``, or less when the model allows less: it refuses to be asked for more.

    What LiteLLM knows of the model goes before what is saved, which can be low only to keep the answers of agents short.
    At an address of its own the model can be any other, so there only the saved limit counts.
    """
    known = None if row.get("base_url") else output_limit(row.get("vendor_name") or "", row.get("name") or "")
    return min(_MOST_TOKENS, known or row.get("max_tokens") or _MOST_TOKENS)


async def ask_judge(
    system: str, question: str, *, caller: str, pii_guard_config: dict[str, Any] | None,
) -> AIMessage:
    """The first answer. JSON was asked for.

    Each model is asked at its own address, with its own key. ``pii_guard_config`` is that of the run it judges.
    Raises ``PIIDetectedError`` when it blocks the question.
    """
    for row in await settings_manager.get_ordered_system_llm_configs():
        try:
            limit = _limit_for(row)
            llm = init_chat_llm_from_db({**row, "temperature": 0.0, "max_tokens": limit}, pii_guard_config)
            answer = await llm.ainvoke(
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
            continue
        if was_cut_off(answer):
            logger.warning(
                "%s: the answer of system model %s/%s was cut off at %d tokens",
                caller, row.get("vendor_name"), row.get("name"), limit,
            )
        return answer
    raise NoJudgeError()


def answer_text(answer: AIMessage) -> str:
    return plain(answer.content)
