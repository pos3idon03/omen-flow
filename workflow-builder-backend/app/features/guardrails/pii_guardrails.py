"""PII detection guardrails: regex-based detection engine and LLM wrapper.

Provides a ``PIIGuardedChatModel`` that transparently wraps any LangChain
``BaseChatModel`` to scan input/output messages for Personally Identifiable
Information, applying a configurable strategy (redact, mask, or block).
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, AsyncIterator, Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage

from app.models.pii import PIIGuardConfig, PIIMatch, PIIStrategy, PIIType
from app.utils.config import get_pii_guard_config
from app.utils.errors import PIIDetectedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Regex patterns per PII type
# ---------------------------------------------------------------------------

_PII_PATTERNS: dict[PIIType, re.Pattern[str]] = {
    PIIType.EMAIL: re.compile(
        r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
    ),
    PIIType.CREDIT_CARD: re.compile(
        r"\b(?:\d[ \-]*?){13,19}\b",
    ),
    PIIType.PHONE: re.compile(
        r"(?<![/\d])"
        r"(?:\+\d{1,3}[\s\-.]?)?"
        r"(?:\(?\d{2,4}\)?[\s\-.])"
        r"\d{3,4}[\s\-.]?\d{3,4}"
        r"(?![/\d])",
    ),
    PIIType.SSN: re.compile(
        r"(?<![/\d])\b\d{3}[\-\s]\d{2}[\-\s]\d{4}\b(?![/\d])",
    ),
    PIIType.IP: re.compile(
        r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}"
        r"(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b",
    ),
    PIIType.API_KEY: re.compile(
        r"\b(?:sk|pk|api|key|token)[-_][A-Za-z0-9\-_]{20,}\b",
        re.IGNORECASE,
    ),
}

_URL_PATTERN = re.compile(
    r"https?://[^\s\]\)>\"']+",
    re.IGNORECASE,
)

_URL_SENSITIVE_PII_TYPES = frozenset({PIIType.PHONE, PIIType.SSN, PIIType.CREDIT_CARD})

# ---------------------------------------------------------------------------
# Luhn check for credit cards (reduces false positives)
# ---------------------------------------------------------------------------


def _passes_luhn(digits: str) -> bool:
    """Return True if *digits* passes the Luhn checksum."""
    nums = [int(d) for d in digits]
    nums.reverse()
    total = 0
    for i, n in enumerate(nums):
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


# ---------------------------------------------------------------------------
# Core detection
# ---------------------------------------------------------------------------


def _build_url_spans(text: str) -> list[tuple[int, int]]:
    """Return (start, end) spans for every URL in *text*."""
    return [(m.start(), m.end()) for m in _URL_PATTERN.finditer(text)]


def _inside_url(start: int, end: int, url_spans: list[tuple[int, int]]) -> bool:
    """Return True if the range [start, end) overlaps any URL span."""
    for us, ue in url_spans:
        if start >= us and end <= ue:
            return True
        if us > end:
            break
    return False


def detect_pii(
    text: str,
    pii_types: Sequence[PIIType],
    whitelisted_emails: Sequence[str] | None = None,
) -> list[PIIMatch]:
    """Scan *text* for all configured PII types and return matches.

    Emails present in *whitelisted_emails* (case-insensitive) are skipped.
    Matches for phone / SSN / credit-card that fall inside a URL are
    discarded to avoid false positives on numeric path segments.
    """
    _whitelisted = {e.lower() for e in (whitelisted_emails or [])}
    url_spans = _build_url_spans(text)
    matches: list[PIIMatch] = []
    for pii_type in pii_types:
        pattern = _PII_PATTERNS.get(pii_type)
        if pattern is None:
            continue
        for m in pattern.finditer(text):
            value = m.group()
            if pii_type in _URL_SENSITIVE_PII_TYPES and _inside_url(m.start(), m.end(), url_spans):
                continue
            if pii_type == PIIType.CREDIT_CARD:
                digits_only = re.sub(r"\D", "", value)
                if len(digits_only) < 13 or not _passes_luhn(digits_only):
                    continue
            if pii_type == PIIType.EMAIL and value.lower() in _whitelisted:
                continue
            matches.append(PIIMatch(
                pii_type=pii_type,
                value=value,
                start=m.start(),
                end=m.end(),
            ))
    matches.sort(key=lambda m: m.start)
    return matches


# ---------------------------------------------------------------------------
# Strategy application
# ---------------------------------------------------------------------------


def _mask_email(value: str) -> str:
    local, _, domain = value.partition("@")
    masked_local = local[0] + "***" if local else "***"
    return f"{masked_local}@{domain}"


def _mask_credit_card(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    return "****-****-****-" + digits[-4:]


def _mask_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if len(digits) >= 4:
        return "***-***-" + digits[-4:]
    return "***"


def _mask_ssn(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    return "***-**-" + digits[-4:] if len(digits) >= 4 else "***-**-****"


def _mask_ip(value: str) -> str:
    parts = value.split(".")
    return f"{parts[0]}.***.***.{parts[-1]}" if len(parts) == 4 else "***.***.***"


def _mask_api_key(value: str) -> str:
    return value[:4] + "..." + value[-4:]


_MASKERS: dict[PIIType, Any] = {
    PIIType.EMAIL: _mask_email,
    PIIType.CREDIT_CARD: _mask_credit_card,
    PIIType.PHONE: _mask_phone,
    PIIType.SSN: _mask_ssn,
    PIIType.IP: _mask_ip,
    PIIType.API_KEY: _mask_api_key,
}


def apply_strategy(
    text: str,
    matches: list[PIIMatch],
    strategy: PIIStrategy,
) -> str:
    """Apply a PII handling strategy to *text* given detected *matches*.

    Raises ``PIIDetectedError`` when strategy is ``block``.
    """
    if not matches:
        return text

    if strategy == PIIStrategy.BLOCK:
        detected_types = list({m.pii_type.value for m in matches})
        raise PIIDetectedError(detected_types)

    result_parts: list[str] = []
    prev_end = 0
    for match in matches:
        if match.start < prev_end:  # the same digits as another kind: they are replaced once, and whole
            prev_end = max(prev_end, match.end)
            continue
        result_parts.append(text[prev_end:match.start])
        if strategy == PIIStrategy.REDACT:
            result_parts.append(f"[REDACTED_{match.pii_type.value.upper()}]")
        elif strategy == PIIStrategy.MASK:
            masker = _MASKERS.get(match.pii_type)
            result_parts.append(masker(match.value) if masker else f"[MASKED_{match.pii_type.value.upper()}]")
        prev_end = match.end
    result_parts.append(text[prev_end:])
    return "".join(result_parts)


# ---------------------------------------------------------------------------
# Message scanning helpers
# ---------------------------------------------------------------------------


def _scan_text(text: str, config: PIIGuardConfig) -> str:
    """Detect PII in *text* and apply the strategy, returning cleaned text."""
    matches = detect_pii(text, config.pii_types, config.whitelisted_emails)
    if not matches:
        return text
    logger.warning(
        "PII detected: %s",
        ", ".join(f"{m.pii_type.value}" for m in matches),
    )
    return apply_strategy(text, matches, config.strategy)


def _scan_message(msg: BaseMessage, config: PIIGuardConfig) -> BaseMessage:
    """*msg*, or a copy without PII. With an image the content is a list, whose texts are scanned."""
    if isinstance(msg.content, str):
        cleaned: Any = _scan_text(msg.content, config)
    else:
        cleaned = [
            _scan_text(part, config) if isinstance(part, str)
            else {**part, "text": _scan_text(part["text"], config)} if isinstance(part.get("text"), str)
            else part
            for part in msg.content
        ]
    return msg if cleaned == msg.content else msg.model_copy(update={"content": cleaned})


_IMAGE_PARTS = {"image_url", "image", "input_image"}
# What ``GeminiNormalizer.flatten_multimodal_for_tools`` makes of an image.
_IMAGE_ADDRESS = re.compile(r"\[Attached image URL: .*\]")
_IMAGE_NOT_SENT = (
    "[An image is attached here, but it was not sent to you, because the guard for personal data cannot check images. "
    "Tell the user so when the answer needs the image.]"
)


def _without_image(part: Any, note: str) -> Any:
    """This text or part of a message, or a note in the place of an image: nobody can tell what it shows."""
    if isinstance(part, str):
        return _IMAGE_ADDRESS.sub(note, part)
    if part.get("type") in _IMAGE_PARTS:
        return {"type": "text", "text": note}
    return {**part, "text": _without_image(part["text"], note)} if isinstance(part.get("text"), str) else part


def _sanitize_input_messages(
    messages: list[BaseMessage],
    config: PIIGuardConfig,
    note: str,
) -> list[BaseMessage]:
    """Return a copy of *messages* with PII, and images that are held back, removed from human messages."""
    def clean(msg: HumanMessage) -> BaseMessage:
        if config.hold_back_images:
            content = msg.content
            content = (
                _without_image(content, note) if isinstance(content, str) else [_without_image(part, note) for part in content]
            )
            msg = msg.model_copy(update={"content": content})
        return _scan_message(msg, config)

    return [clean(msg) if isinstance(msg, HumanMessage) else msg for msg in messages]


def _sanitize_output(
    response: BaseMessage,
    config: PIIGuardConfig,
) -> BaseMessage:
    """Return *response* with PII removed from AI messages."""
    return _scan_message(response, config) if isinstance(response, AIMessage) else response


# ---------------------------------------------------------------------------
# PIIGuardedChatModel wrapper (composition-based)
# ---------------------------------------------------------------------------


class PIIGuardedChatModel:
    """Transparent wrapper that intercepts ``invoke``, ``ainvoke`` and ``astream``
    to scan for PII while delegating everything else to the underlying model.

    This uses composition rather than inheritance so it works with any
    ``BaseChatModel`` subclass (``ChatLiteLLM``, ``ChatGoogleGenerativeAI``,
    etc.) without needing to replicate internal APIs.
    """

    def __init__(self, llm: Any, config: PIIGuardConfig) -> None:
        self._llm = llm
        self._config = config

    @property
    def underlying(self) -> Any:
        return self._llm

    # -- Delegated interface methods that nodes rely on --------------------
    # Each returns a new model. Through ``__getattr__`` that would be one without the guard.

    def bind(self, **kwargs: Any) -> "PIIGuardedChatModel":
        return PIIGuardedChatModel(self._llm.bind(**kwargs), self._config)

    def bind_tools(self, *args: Any, **kwargs: Any) -> "PIIGuardedChatModel":
        bound = self._llm.bind_tools(*args, **kwargs)
        return PIIGuardedChatModel(bound, self._config)

    def with_structured_output(self, *args: Any, **kwargs: Any) -> "PIIGuardedChatModel":
        structured = self._llm.with_structured_output(*args, **kwargs)
        return PIIGuardedChatModel(structured, self._config)

    # -- What goes to the model and what comes back ------------------------

    def clean_input(self, messages: Any) -> Any:
        if self._config.apply_to_input and isinstance(messages, list):
            # All that a model gets that only draws is what to draw, so a note would be in the picture.
            note = "" if getattr(self._llm, "only_draws", False) else _IMAGE_NOT_SENT
            return _sanitize_input_messages(messages, self._config, note)
        return messages

    def clean_output(self, response: Any) -> Any:
        if self._config.apply_to_output and isinstance(response, BaseMessage):
            return _sanitize_output(response, self._config)
        return response

    def invoke(self, messages: Any, **kwargs: Any) -> Any:
        return self.clean_output(self._llm.invoke(self.clean_input(messages), **kwargs))

    async def ainvoke(self, messages: Any, **kwargs: Any) -> Any:
        return self.clean_output(await self._llm.ainvoke(self.clean_input(messages), **kwargs))

    async def astream(self, messages: Any, **kwargs: Any) -> AsyncIterator[Any]:
        # shortcut: the answer is not scanned, as a value can be in two chunks; collect it once an agent streams this way
        async for chunk in self._llm.astream(self.clean_input(messages), **kwargs):
            yield chunk

    # -- Pass-through for any other attribute ------------------------------

    def __getattr__(self, name: str) -> Any:
        return getattr(self._llm, name)


# ---------------------------------------------------------------------------
# Public factory
# ---------------------------------------------------------------------------


def guard_in_use(config: dict[str, Any] | None) -> dict[str, Any]:
    """The guard of a workflow or an agent. Without one it is that of the server."""
    return get_pii_guard_config() if config is None else config


def holds_back_images(config: dict[str, Any] | None) -> bool:
    """Whether no model may get an image: not the one of the agent, and none that reads files for it."""
    guard = guard_in_use(config)
    return bool(guard.get("enabled") and guard.get("apply_to_input", True) and guard.get("hold_back_images"))


def wrap_with_pii_guard(llm: Any, config: dict[str, Any]) -> Any:
    """Wrap *llm* with PII guardrails if the config says so.

    Accepts either a raw dict (from ``get_pii_guard_config()``) or a
    ``PIIGuardConfig`` instance.
    """
    if isinstance(config, dict):
        guard_config = PIIGuardConfig(**config)
    else:
        guard_config = config

    if not guard_config.enabled:
        return llm

    logger.info(
        "PII guard enabled: strategy=%s, types=%s, input=%s, output=%s",
        guard_config.strategy.value,
        [t.value for t in guard_config.pii_types],
        guard_config.apply_to_input,
        guard_config.apply_to_output,
    )
    return PIIGuardedChatModel(llm, guard_config)
