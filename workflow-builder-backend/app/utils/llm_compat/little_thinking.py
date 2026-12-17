"""Asks a model for an answer that has to come soon, such as a check while somebody waits."""

from typing import Any

from app.utils.errors import PIIDetectedError
from app.utils.llm_compat.transient_errors import is_transient_llm_error
from app.utils.logger import get_logger

logger = get_logger(__name__)

_MOST_TOKENS = 4000  # of an answer, and of the little thinking before it


async def ask_with_little_thinking(llm: Any, messages: list[Any], **options: Any) -> Any:
    """The reply of ``llm``, without thinking if it can, else with little, else as it always answers.

    LiteLLM translates these words for each vendor. Some models cannot stop thinking, and some know no such setting:
    they refuse at once, and are asked again. Only this call is changed, and a guard around ``llm`` stays.
    """
    for effort in ("none", "low"):
        try:
            return await llm.ainvoke(messages, reasoning_effort=effort, max_tokens=_MOST_TOKENS, **options)
        except PIIDetectedError:
            raise
        except Exception as exc:
            if is_transient_llm_error(exc):
                raise
            logger.info("A model does not take reasoning_effort=%s (%s)", effort, type(exc).__name__)
    return await llm.ainvoke(messages, **options)
