"""Why a call of a model failed, in words of our own.

The text of a provider can hold a part of a prompt, an address or a key. It is
only searched here, never passed on. Nothing is imported for it: an exception
of a provider's library is known by the package of its class.
"""

import re

REFUSED = "The AI provider refused"
SENTENCES = {
    "unreachable": (
        "The AI model cannot be reached, or it did not answer in time. "
        "Check which model is chosen, under Settings or in the agent, or choose another one."
    ),
    "key": (
        f"{REFUSED} access: the API key of this model is missing, wrong or not allowed to use it. "
        "Check the key of the model, or choose another model."
    ),
    "spending limit": (
        f"{REFUSED} this: the spending limit of its API key is reached. "
        "Raise the limit at the provider, or choose another model."
    ),
    "too many requests": (
        "The AI provider is getting too many requests right now. "
        "Please wait a minute and try again, or choose another model."
    ),
    "unknown model": (
        "The AI provider does not know the chosen model. Choose another model, under Settings or in the agent."
    ),
    "too long": (
        "This is too long for the AI model. "
        "Start a new conversation, send less text at once, or choose a model that can read more."
    ),
    "content filter": (
        "The AI provider's content filter blocked this request. Take brand names, logos, real people or sensitive subjects "
        "out of the text: in your request, or in the instructions of the agent that writes it. Or choose another model."
    ),
    "provider down": (
        "The AI provider has a problem and could not answer. Please try again later, or choose another model."
    ),
}
_LIBRARIES = ("litellm.", "openai.", "google.genai.")
_TOO_LONG = re.compile(
    r"maximum (context|prompt) length|context_length_exceeded|context window|prompt is too long|maximum number of tokens|"
    r"reduce the length of the messages|exceed context limit|longer than the model.s context length|"
    r"exceeds the available context size|greater than the context length|input is too long for requested model|"
    r"request too large|tokens must be reduced"  # a 429 of OpenAI: this one request is over the limit per minute
)
_SPENT = re.compile(
    r"insufficient[ _](quota|credit|balance|funds)|key limit exceeded|credit (balance|limit)|available credits|"
    r"spending limit|api usage limits|billing[ _]hard[ _]limit"
)
# Only what a provider says of itself: a text that it repeats can speak of a content policy too.
_FILTERED = re.compile(
    r"content_policy_violation|contentpolicyviolation|moderation_blocked|responsible_?ai_?policy|prohibited_content|"
    r"(blocked|rejected|flagged) [\w ]{0,60}(content moderation|content filter|safety (system|filter))|"
    r"\b(request|content) (was )?moderated\b|\binput was flagged\b"
)
# What only the makers of images and videos say. In a chat the same words can be of the person.
_FILTERED_MEDIA = re.compile(r"sensitive ?content|sensitive information|responsible ai practices|prompt blocked: safety")
_BAD_KEY = re.compile(r"api key not valid|missing (\w+ )?api key|missing credentials")
_NO_MODEL = re.compile(r"not a valid model|unmapped llm provider|llm provider not provided")
_NO_CONNECTION = re.compile(r"connect|name or service not known|timed out")


def is_filtered(text: str) -> bool:
    """Whether a provider says here that its content filter has blocked the request for an image or a video."""
    text = text.lower()
    return bool(_FILTERED.search(text) or _FILTERED_MEDIA.search(text))


def _refusal(exc: BaseException | None) -> BaseException | None:
    """The error of a provider's library that ``exc`` is, or that it was raised ``from``.

    Not one that was only being handled (``__context__``): then something else has failed.
    """
    for _ in range(10):  # causes can form a ring
        if exc is None or any(f"{cls.__module__}.".startswith(_LIBRARIES) for cls in type(exc).__mro__):
            return exc
        exc = exc.__cause__
    return None


def _status(refusal: BaseException) -> int | None:
    found = (getattr(refusal, name, None) for name in ("status_code", "code"))
    return next((status for status in found if isinstance(status, int)), None)


def _kind(refusal: BaseException) -> str:
    """A key of ``SENTENCES``, or nothing."""
    classes = {cls.__name__ for cls in type(refusal).__mro__}
    if classes & {"ContextWindowExceededError", "ContextOverflowError"}:
        return "too long"
    if "ContentPolicyViolationError" in classes:
        return "content filter"
    if "APITimeoutError" in classes:
        return "unreachable"
    text = f"{refusal} {getattr(refusal, 'body', None)}".lower().split("traceback")[0].replace("apiconnectionerror", "")
    status = _status(refusal)
    if status is None or status >= 500:
        if _TOO_LONG.search(text):  # a provider behind another one, or in the middle of a stream
            return "too long"
        if _FILTERED.search(text):
            return "content filter"
        # LiteLLM gives 500 also to what never reached a provider.
        if _BAD_KEY.search(text):
            return "key"
        if _NO_CONNECTION.search(text):
            return "unreachable"
        # What else it calls APIConnectionError is any fault on the way, also one of its own.
        return "provider down" if status and "APIConnectionError" not in classes else ""
    for kind, words in (("too long", _TOO_LONG), ("spending limit", _SPENT), ("key", _BAD_KEY), ("unknown model", _NO_MODEL), ("content filter", _FILTERED)):
        if words.search(text):
            return kind
    return {
        401: "key", 403: "key", 402: "spending limit", 404: "unknown model", 429: "too many requests",
    }.get(status, "")


def is_of_a_provider(exc: BaseException) -> bool:
    """Whether the call of a model has failed with ``exc``, for whatever reason."""
    return _refusal(exc) is not None


def sentence_about(exc: BaseException) -> str:
    """What people may read about the call of a model that ``exc`` ended. Empty when it was none, or for no known reason."""
    refusal = _refusal(exc)
    return SENTENCES.get(_kind(refusal), "") if refusal else ""


def name_for_logs(exc: BaseException) -> str:
    """The type of ``exc``, and of a model call also the kind of failure and the status code."""
    refusal = _refusal(exc)
    about = [str(part) for part in (_kind(refusal), _status(refusal)) if part] if refusal else []
    return type(exc).__name__ + (f" ({', '.join(about)})" if about else "")
