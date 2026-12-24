"""When a provider refuses, people read what is wrong in words of our own. Never a word of the provider."""

import json

import httpx
import openai
import pytest
from google.genai.errors import ClientError, ServerError
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from litellm import exceptions as refused
from postgrest.exceptions import APIError as DatabaseError

from app.features.agents import agent_planner_manager
from app.features.workflow import routing_agent
from app.features.queue import worker
from app.utils.errors import UNEXPECTED_MESSAGE, RunStoppedError, WorkflowExecutionError, text_for_people
from app.utils.model_errors import SENTENCES, name_for_logs

SECRET = "purple elephant at http://10.1.2.3:11434 with sk-or-v1-secret"
REQUEST = httpx.Request("POST", "https://api.example/v1")
AT = {"llm_provider": "openai", "model": "x"}
NO_OLLAMA = refused.APIConnectionError(
    "OllamaException - Cannot connect to host ollama:11434 ssl:default [Name or service not known]",
    llm_provider="ollama", model="llama3.2:3b",
)
LIMIT = refused.APIError(
    403, "APIError: OpenrouterException - Key limit exceeded (weekly limit). Manage it using "
    "https://openrouter.ai/settings/keys. $3.62 of $2.00 used; resets 2026-12-14", "openrouter", "x",
)


def answer(status: int) -> httpx.Response:
    return httpx.Response(status, request=REQUEST)


def google(kind: type, status: int, text: str):
    return kind(status, {"error": {"code": status, "message": f"{text} {SECRET}", "status": "X"}})


def wrapped(error: Exception, by: Exception) -> Exception:
    try:
        raise by from error
    except Exception as exc:
        return exc


CASES = [
    # as they came from a local installation
    ("unreachable", NO_OLLAMA, 500),
    ("spending limit", LIMIT, 403),
    # as LiteLLM gives them
    ("unreachable", refused.InternalServerError(f"OpenAIException - Connection error. {SECRET}", **AT), 500),
    ("unreachable", refused.Timeout(f"Timeout Error: {SECRET}", **AT), 408),
    ("key", refused.AuthenticationError(f"Incorrect API key provided: {SECRET}", **AT), 401),
    ("key", refused.PermissionDeniedError(SECRET, response=answer(403), **AT), 403),
    ("key", refused.InternalServerError("OpenAIException - Missing credentials. Please pass an `api_key`", **AT), 500),
    ("key", refused.APIConnectionError("Missing Gemini API key. Set the GEMINI_API_KEY\nTraceback ...", **AT), 500),
    ("spending limit", refused.PaymentRequiredError(SECRET, **AT), 402),
    ("spending limit", refused.APIError(402, SECRET, **AT), 402),
    ("spending limit", refused.RateLimitError(SECRET, body={"code": "insufficient_quota"}, **AT), 429),
    ("spending limit", refused.BadRequestError(f"Your credit balance is too low. {SECRET}", **AT), 400),
    ("too many requests", refused.RateLimitError(f"Rate limit reached {SECRET}", **AT), 429),
    # A 429 that no waiting helps, as this one request is over the limit.
    ("too long", refused.RateLimitError(
        f"Request too large for x on tokens per min (TPM): Limit 30000, Requested 31025. {SECRET}", **AT), 429),
    ("too long", refused.RateLimitError(f"The input or output tokens must be reduced in order to run {SECRET}", **AT), 429),
    ("too many requests", refused.RateLimitError(
        f"Rate limit reached for x on tokens per min (TPM): Limit 30000, Used 29000, Requested 2000. {SECRET}", **AT), 429),
    ("unknown model", refused.NotFoundError(f"The model `x` does not exist {SECRET}", **AT), 404),
    ("unknown model", refused.BadRequestError(f"OpenrouterException - x is not a valid model ID {SECRET}", **AT), 400),
    ("unknown model", refused.LiteLLMUnknownProvider("x"), 400),
    ("unknown model", refused.BadRequestError("LLM Provider NOT provided. You passed model=x", **AT), 400),
    ("too long", refused.ContextWindowExceededError(SECRET, **AT), 400),
    ("too long", refused.BadRequestError(f"This endpoint's maximum context length is 8 tokens {SECRET}", **AT), 400),
    *(("too long", refused.BadRequestError(f"{text} {SECRET}", **AT), 400) for text in (
        "This model's maximum prompt length is 131072 but the request contains 200000 tokens.",
        "Please reduce the length of the messages or completion.",
        "input length and `max_tokens` exceed context limit: 188240 + 21333 > 200000",
        "The input (40000 tokens) is longer than the model's context length (32768 tokens).",
        "the request exceeds the available context size, try increasing it",
        "The number of tokens to keep from the initial prompt is greater than the context length.",
        "Input is too long for requested model",
    )),
    ("too long", refused.BadGatewayError(f"This endpoint's maximum context length is 8 tokens {SECRET}", **AT), 502),
    ("too long", openai.APIError("This endpoint's maximum context length is 8 tokens", REQUEST, body=None), None),
    ("provider down", refused.InternalServerError(SECRET, **AT), 500),
    ("provider down", refused.BadGatewayError(SECRET, **AT), 502),
    ("provider down", refused.ServiceUnavailableError(SECRET, **AT), 503),
    ("provider down", refused.APIError(529, SECRET, **AT), 529),
    ("content filter", refused.ContentPolicyViolationError(SECRET, **AT), 400),
    ("content filter", refused.BadRequestError(f"Your request was rejected by our safety system {SECRET}", **AT), 400),
    ("content filter", openai.BadRequestError(SECRET, response=answer(400), body={"code": "content_policy_violation"}), 400),
    ("content filter", refused.InternalServerError(f"moderation_blocked {SECRET}", **AT), 500),  # of a provider behind another one
    # as the libraries of OpenAI and Google give them
    ("unreachable", openai.APIConnectionError(request=REQUEST), None),
    ("unreachable", openai.APITimeoutError(REQUEST), None),
    ("key", openai.AuthenticationError(SECRET, response=answer(401), body=None), 401),
    ("key", wrapped(google(ClientError, 403, "denied"), ChatGoogleGenerativeAIError(SECRET)), 403),
    ("key", google(ClientError, 400, "API key not valid."), 400),
    ("too many requests", google(ClientError, 429, "You exceeded your current quota"), 429),
    ("provider down", google(ServerError, 503, "overloaded"), 503),
]


@pytest.mark.parametrize("kind,error,status", CASES)
def test_each_kind_has_its_sentence(kind, error, status):
    assert text_for_people(error) == SENTENCES[kind] != UNEXPECTED_MESSAGE
    assert text_for_people(wrapped(error, RuntimeError(SECRET))) == SENTENCES[kind]
    assert name_for_logs(error) == f"{type(error).__name__} ({kind}{f', {status}' if status else ''})"


def test_the_sentences_say_what_helps():
    assert SENTENCES["spending limit"] == (
        "The AI provider refused this: the spending limit of its API key is reached. "
        "Raise the limit at the provider, or choose another model."
    )
    assert "Settings or in the agent" in SENTENCES["unreachable"]
    assert "in your request, or in the instructions of the agent that writes it" in SENTENCES["content filter"]
    assert len(set(SENTENCES.values())) == 8


@pytest.mark.parametrize("error", [
    httpx.HTTPStatusError(SECRET, request=REQUEST, response=answer(404)),
    httpx.ConnectTimeout(SECRET),
    TimeoutError(SECRET),
    ConnectionError(f"Connection error. {SECRET}"),
    DatabaseError({"code": "404", "message": f"insufficient_quota {SECRET}"}),
    RuntimeError("litellm.RateLimitError: insufficient_quota"),  # only the text of one
], ids=lambda error: type(error).__name__)
def test_anything_else_stays_the_general_sentence(error):
    assert text_for_people(error) == UNEXPECTED_MESSAGE and name_for_logs(error) == type(error).__name__


@pytest.mark.parametrize("error,logged", [
    (refused.BadRequestError(SECRET, **AT), "BadRequestError (400)"),
    (refused.BadRequestError(f"Invalid text: write about our content policy {SECRET}", **AT), "BadRequestError (400)"),
    (refused.BadRequestError(f"Invalid text: a poster about sensitive information {SECRET}", **AT), "BadRequestError (400)"),
    (refused.APIConnectionError(f"'NoneType' has no len() {SECRET}\nTraceback ... connection.py", **AT), "APIConnectionError (500)"),
])
def test_a_refusal_of_another_kind_stays_the_general_sentence_too(error, logged):
    assert text_for_people(error) == UNEXPECTED_MESSAGE and name_for_logs(error) == logged


def test_what_failed_while_a_refusal_was_handled_is_not_the_refusal():
    try:
        try:
            raise LIMIT
        except Exception:
            raise TimeoutError("database")
    except TimeoutError as exc:
        assert text_for_people(exc) == UNEXPECTED_MESSAGE


def test_our_own_errors_keep_their_text():
    assert text_for_people(wrapped(LIMIT, RunStoppedError())) == RunStoppedError().message


@pytest.mark.parametrize("recommends", [True, False])
@pytest.mark.parametrize("error,kind", [(NO_OLLAMA, "unreachable"), (LIMIT, "spending limit")])
async def test_the_planner_tells_it_and_logs_the_kind(fake_db, monkeypatch, caplog, recommends, error, kind):
    class Model:
        async def ainvoke(self, messages):
            raise error

    async def none(*args):
        return []

    monkeypatch.setattr(agent_planner_manager, "init_chat_llm_from_db", lambda config: Model())
    monkeypatch.setattr(agent_planner_manager, "build_tool_catalogue", none)
    events = [event async for event in agent_planner_manager.plan_agent(
        "go", [], include_tool_recommendations=recommends,
    )]
    assert events[-1] == {"type": "error", "content": SENTENCES[kind]}
    assert f"Agent planner failed: {type(error).__name__} ({kind}, {error.status_code})" in caplog.text
    assert "ollama:11434" not in caplog.text and "$2.00" not in caplog.text


async def test_slack_and_telegram_are_told_too(fake_db, fake_redis, monkeypatch):
    told = []

    async def fails(*args, **kwargs):
        raise WorkflowExecutionError(SENTENCES["spending limit"]) from LIMIT

    async def tell(channel_id, channel_type, payload, text):
        told.append(text)

    monkeypatch.setattr(routing_agent, "route_incoming_message", fails)
    monkeypatch.setattr(worker, "_tell_sender", tell)
    await worker.run_routed_trigger({"job_try": 1}, "c", "slack", "go", {}, {})
    assert told == [SENTENCES["spending limit"]]
