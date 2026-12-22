"""Typed decisions: named questions about a text, each answered with its probabilities.

The decision models of the settings are asked in order, primary first. A config of a vendor whose adapter
``answers_decisions`` (Jev of TypeSafe) is asked at the System One API, at its own address or at any that hosts
that API, such as Azure AI Foundry. So is a config of type ``decision`` of a vendor with a ``decisions_host``
(OpenRouter), whose decision models refuse chat completions. Any other config is a chat model that answers in its
place, through the adapter of TypeSafe: OpenRouter, Azure, Ollama or any vendor that LiteLLM knows. Both give the same
``SystemOneResponse``.
"""

import asyncio
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx2
from langchain_core.messages import AIMessage, convert_to_messages
from system_one_adapter import AsyncSystemOneAdapterClient
from system_one_adapter.providers.base import Message, ProviderResult
from typesafe_sdk import AsyncTypeSafeClient, Noul, Question, SystemOneResponse, TypeSafeError

from app.features.guardrails.pii_guardrails import text_to_search_with
from app.features.settings.settings_manager import get_system_decision_configs
from app.features.workflow.llm_provider import (
    NO_KEY,
    _extract_base_url,
    _extract_model_string,
    check_model_address,
    init_chat_llm_from_db,
    key_for,
)
from app.utils.errors import LLMConnectionError, PIIDetectedError, WorkflowBuilderError
from app.utils.llm_compat import adapter_for
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import count_call, counted_as, nobody_waits_for_lines

logger = get_logger(__name__)

TIMEOUT_SECONDS = 30
_TRANSPORT: httpx2.AsyncBaseTransport | None = None  # the tests answer in place of the API


class NoDecisionModelError(WorkflowBuilderError):
    def __init__(self) -> None:
        super().__init__("No decision model is chosen. Please choose one in the settings.", status_code=409)


class DecisionFailedError(WorkflowBuilderError):
    def __init__(self) -> None:
        super().__init__("No decision model could answer. Please check the decision models in the settings.", status_code=502)


@counted_as("decisions")
async def decide(
    state: str,
    questions: Mapping[str, Question],
    *,
    pii_guard_config: dict[str, Any] | None = None,
) -> SystemOneResponse:
    """The answers of the first decision model of the settings that can give them."""
    rows = await get_system_decision_configs()
    if not rows:
        raise NoDecisionModelError()
    for row in rows:
        try:
            with nobody_waits_for_lines():
                return await asyncio.wait_for(_ask(row, state, questions, pii_guard_config), TIMEOUT_SECONDS)
        except PIIDetectedError:  # the guard blocks it for every model
            raise
        except Exception as exc:  # the next one may answer
            logger.warning("Decision model %s failed: %s", _extract_model_string(row), type(exc).__name__)
    raise DecisionFailedError()


@counted_as("connection_test")
async def test_decision_connection(row: dict[str, Any]) -> dict[str, Any]:
    """Ask this config one question, for the test of its connection. Says why when it cannot answer."""
    start = time.perf_counter()
    try:
        probe = {"probe": Noul(instructions="The text is about the sky.")}
        with nobody_waits_for_lines():
            await asyncio.wait_for(_ask(row, "The sky is blue.", probe, None), TIMEOUT_SECONDS)
    except Exception as exc:
        # The host that was entered writes this text, so it stays short and on one line.
        logger.error("Decision model test failed: %s: %.300r", type(exc).__name__, str(exc))
        raise LLMConnectionError(str(exc) or type(exc).__name__) from exc
    latency_ms = round((time.perf_counter() - start) * 1000, 1)
    return {"status": "ok", "message": "Decision model answered", "latency_ms": latency_ms}


async def _ask(
    row: dict[str, Any], state: str, questions: Mapping[str, Question], pii_guard_config: dict[str, Any] | None,
) -> SystemOneResponse:
    adapter = adapter_for(row)
    if adapter.answers_decisions or (adapter.decisions_host and row.get("type") == "decision"):
        return await _ask_system_one(row, text_to_search_with(state, pii_guard_config), questions)
    # The guard of the chat model removes the personal data.
    llm = init_chat_llm_from_db(row, pii_guard_config=pii_guard_config, skip_type_check=True)
    async with AsyncSystemOneAdapterClient(
        structured_outputs=False,  # JSON in the prompt: any chat model can answer so
        llm_answer_mode="probabilities", normalize_probabilities=True, n_retry_malformed_structure=1,
    ) as client:
        return await client.system_one(state, questions, model=_ChatModel(llm, _extract_model_string(row)))


async def _ask_system_one(row: dict[str, Any], state: str, questions: Mapping[str, Question]) -> SystemOneResponse:
    base_url = _extract_base_url(row)
    check_model_address(_extract_model_string(row), base_url)
    # Without a key of its own, only TypeSafe gets that of this server (TYPESAFE_API_KEY), never an address entered here.
    api_key = key_for(base_url, row.get("api_key"))
    name = row.get("name")
    adapter = adapter_for(row)
    if adapter.decisions_host:
        name = _extract_model_string(row).split("/", 1)[1]  # without the vendor, also when the name begins with it
        # Never None: the SDK would send TYPESAFE_API_KEY to this other vendor.
        api_key = api_key or (None if base_url else os.getenv(adapter.decisions_key_variable)) or NO_KEY
        base_url = (base_url or adapter.decisions_host).removesuffix("/v1")  # the SDK adds it
    client = AsyncTypeSafeClient(
        api_key=api_key, base_url=base_url, model=name,
        timeout=TIMEOUT_SECONDS, transport=_TRANSPORT,
    )
    began = datetime.now(UTC)
    async with client:
        reply = await client.system_one(state, questions)
    spent = {"input_tokens": reply.usage.input_tokens, "output_tokens": reply.usage.output_tokens}
    await count_call(
        AIMessage("", usage_metadata={**spent, "total_tokens": sum(spent.values())}), _extract_model_string(row), began,
    )  # no model of LangChain is asked
    return reply


@dataclass
class _ChatModel:
    """A chat model of the app, with its key, address and guard, as a provider of the adapter of TypeSafe."""

    llm: Any
    model_name: str

    async def request(self, messages: list[Message], *, schema: dict[str, Any], structured: bool) -> ProviderResult:
        # Messages, not pairs: the guard scans only the messages of a person.
        reply = await self.llm.ainvoke(convert_to_messages([(message.role, message.content) for message in messages]))
        usage = getattr(reply, "usage_metadata", None) or {}
        return ProviderResult(extract_text_content(reply.content), usage.get("input_tokens"), usage.get("output_tokens"))

    def translate_error(self, error: Exception) -> TypeSafeError:
        return error if isinstance(error, TypeSafeError) else TypeSafeError(type(error).__name__)
