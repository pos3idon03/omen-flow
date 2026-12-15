"""The model that judges: the system models in their order, each built like any other model of the app."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.observability import activity_manager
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
) -> tuple[AIMessage, dict[str, str]]:
    """The first answer (JSON was asked for), and the vendor and name of the model that gave it.

    Each model is asked at its own address, with its own key. ``pii_guard_config`` is that of the run it judges.
    Raises ``PIIDetectedError`` when it blocks the question.
    """
    for row in await settings_manager.get_ordered_system_llm_configs():
        try:
            llm = init_chat_llm_from_db({**row, "temperature": 0.0, "max_tokens": max_tokens}, pii_guard_config)
            answer = await llm.ainvoke(
                [SystemMessage(content=system), HumanMessage(content=question)],
                # Without the callbacks of the run: an agent's chat shows every answer that they report.
                config={"callbacks": []},
                response_format={"type": "json_object"},
            )
            return answer, {key: row.get(key) or "" for key in ("vendor_name", "name")}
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


async def log_judge_usage(
    answer: AIMessage,
    model: dict[str, str],
    *,
    thread_id: str,
    workflow_id: str,
    workflow_name: str,
    actor_name: str,
    node_name: str,
    node_type: str,
) -> None:
    """Record what an answer of ``ask_judge`` cost. An evaluation never fails because of this."""
    try:
        usage = await activity_manager.extract_usage_details(
            answer, configured_vendor_name=model["vendor_name"], configured_model_name=model["name"],
        )
        del usage["vendor_name"]  # an event has none
        await activity_manager.log_event(
            source="evaluation", event_type="llm_response",
            thread_id=thread_id, workflow_id=workflow_id or None, workflow_name=workflow_name,
            actor_name=actor_name, node_name=node_name, node_type=node_type, **usage,
        )
    except Exception as exc:
        logger.warning("Failed to log the usage of %s for thread %s: %s", actor_name, thread_id, type(exc).__name__)
