"""The decision model chooses the workflow for a message on a bot, or none of them."""

from __future__ import annotations

import asyncio
from typing import Any

from typesafe_sdk import Choice

from app.features.decisions.decision_service import DecisionFailedError, NoDecisionModelError, decide
from app.features.settings.settings_manager import get_decision_confidence_threshold
from app.features.workflow.workflows_liaison_internal.types import LiaisonRouteResult
from app.utils.errors import PIIDetectedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

NONE = "none"
ROUTING_SECONDS = 8  # for all decision models together: the sender waits, and the liaison model can still choose
_INSTRUCTIONS = "Which workflow should handle this message? Choose none when no workflow fits it."


async def route_with_decision_model(workflows: list[dict[str, Any]], message: str) -> LiaisonRouteResult:
    """Empty when it chooses none, or a workflow below the threshold of the settings.

    ``message`` is all that the model gets: the caller adds a summary of the files or a clarification to it.
    The keys are w1, w2 and so on, not the ids: a guard could change an id in the prompt of a chat model.
    The alternatives are the other workflows by their probability.
    Raises ``NoDecisionModelError``, ``PIIDetectedError``, and ``DecisionFailedError`` for anything else that fails.
    """
    ids = {f"w{n}": str(one["id"]) for n, one in enumerate(workflows, start=1)}
    criteria = {key: f"{one['name']}: {one['description']}" if one.get("description") else one["name"]
                for key, one in zip(ids, workflows)}
    criteria[NONE] = "No workflow fits: a general question or request for the assistant"
    question = {"workflow": Choice(instructions=_INSTRUCTIONS, criteria=criteria)}
    try:
        # A bot has no guard of its own: the decision model applies the guard of the settings.
        answer = (await asyncio.wait_for(decide(message, question), ROUTING_SECONDS)).answers["workflow"]
        threshold = await get_decision_confidence_threshold()
        logger.info("Decision model chose %s at %.2f, threshold %.2f", answer.choice, answer.confidence, threshold)
        if answer.choice not in ids or answer.confidence < threshold:
            return LiaisonRouteResult.empty()
        others = sorted((key for key in answer.probabilities if key in ids and key != answer.choice),
                        key=lambda key: answer.probabilities[key], reverse=True)
    except (NoDecisionModelError, DecisionFailedError, PIIDetectedError):
        raise
    except Exception as exc:  # too slow, or an answer that is of no use
        logger.warning("Decision model gave no usable choice: %s", type(exc).__name__)
        raise DecisionFailedError() from exc
    return LiaisonRouteResult(primary_workflow_id=ids[answer.choice], ranked_alternatives=[ids[k] for k in others[:3]])
