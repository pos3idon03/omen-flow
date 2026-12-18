"""PII detection guardrails: regex-based detection engine and LLM wrapper.

Provides a ``PIIGuardedChatModel`` that transparently wraps any LangChain
``BaseChatModel`` to scan input/output messages for Personally Identifiable
Information, applying a configurable strategy (redact, mask, or block).
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, AsyncIterator, Callable, Iterable, Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, BaseMessageChunk, HumanMessage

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


def _scan_message(msg: BaseMessage, config: PIIGuardConfig, keys: tuple[str, ...] = ("text",)) -> BaseMessage:
    """*msg*, or a copy without PII. With an image the content is a list, whose texts under ``keys`` are scanned."""
    if isinstance(msg.content, str):
        cleaned: Any = _scan_text(msg.content, config)
    else:
        cleaned = [
            _scan_text(part, config) if isinstance(part, str)
            else {**part, **{key: _scan_text(part[key], config) for key in keys if isinstance(part.get(key), str)}}
            for part in msg.content
        ]
    return msg if cleaned == msg.content else msg.model_copy(update={"content": cleaned})


_IMAGE_PARTS = {"image_url", "image", "input_image"}
# What ``with_image_addresses`` of the Gemini adapter makes of an image.
# A judge gets only the beginning of a text, so the end of it can be missing.
_IMAGE_ADDRESS = re.compile(r"\[Attached image URL: (?:.*\]|.*)")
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
        return _scan_message(msg, config) if config.enabled and config.apply_to_input else msg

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
        if isinstance(messages, list):
            # All that a model gets that only draws is what to draw, so a note would be in the picture.
            note = "" if getattr(self._llm, "only_draws", False) else _IMAGE_NOT_SENT
            return _sanitize_input_messages(messages, self._config, note)
        return messages

    def clean_output(self, response: Any) -> Any:
        if self._config.enabled and self._config.apply_to_output and isinstance(response, BaseMessage):
            return _sanitize_output(response, self._config)
        return response

    def changes(self, text: str) -> bool:
        """Whether this text would not get to the model, or back from it, as it is. Raises when it is blocked."""
        [given] = self.clean_input([HumanMessage(text)])
        return not given.content == self.clean_output(AIMessage(text)).content == text

    def invoke(self, messages: Any, **kwargs: Any) -> Any:
        return self.clean_output(self._llm.invoke(self.clean_input(messages), **kwargs))

    async def ainvoke(self, messages: Any, **kwargs: Any) -> Any:
        return self.clean_output(await self._llm.ainvoke(self.clean_input(messages), **kwargs))

    async def astream(self, messages: Any, **kwargs: Any) -> AsyncIterator[Any]:
        if not hasattr(self._llm, "astream"):  # as a model that only draws
            yield await self.ainvoke(messages, **kwargs)
            return
        scans = self._config.enabled and self._config.apply_to_output
        whole = None
        async for chunk in self._llm.astream(self.clean_input(messages), **kwargs):
            if not scans or not isinstance(chunk, BaseMessage):
                yield chunk  # only a message is scanned (``clean_output``)
            elif not isinstance(chunk, BaseMessageChunk):
                yield self.clean_output(chunk)  # a whole answer, of a model that does not stream; no chunk adds to it
            else:
                # A value can be in two chunks, so the answer is scanned whole. Until then empty chunks show that it comes.
                whole = chunk if whole is None else whole + chunk
                yield AIMessageChunk(content="")
        if whole is not None:
            yield self.clean_output(whole)

    # -- Pass-through for any other attribute ------------------------------

    def __getattr__(self, name: str) -> Any:
        return getattr(self._llm, name)


# ---------------------------------------------------------------------------
# Public factory
# ---------------------------------------------------------------------------


def guard_in_use(config: dict[str, Any] | None) -> dict[str, Any]:
    """The guard of a workflow or an agent. Without one it is that of the server."""
    return get_pii_guard_config() if config is None else config


_HELD_IN_RUN = "images_held_in_run"


def holds_back_images(config: dict[str, Any] | None) -> bool:
    """Whether no model may get an image: not the one of the agent, and none that reads files for it.

    When the guard of the server says so, no other one can allow it.
    """
    return any(
        guard.get(_HELD_IN_RUN) or guard.get("enabled") and guard.get("apply_to_input", True) and guard.get("hold_back_images")
        for guard in (config or {}, get_pii_guard_config())
    )


def with_images_held_back(config: dict[str, Any] | None) -> dict[str, Any]:
    """This guard, which also holds back images. What it does with text stays the same, also when it is off."""
    return {**guard_in_use(config), _HELD_IN_RUN: True}


def guard_in_run(
    shared: dict[str, Any] | None, nodes: list[dict[str, Any]], own: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The guard of one of the ``nodes`` of a workflow: the ``shared`` one of the workflow, or else its ``own``.

    All nodes share the messages, so when one of these guards holds back images, every node does.
    """
    guard = own if shared is None else shared
    guards = [shared, *((node.get("config") or {}).get("pii_guard_config") for node in nodes)]
    return with_images_held_back(guard) if any(map(holds_back_images, guards)) else guard


def strictest_guard(guards: Iterable[dict[str, Any] | None]) -> dict[str, Any]:
    """One guard that removes all that any of these, or that of the server, removes: for a model that sees a whole run.

    Which agent said what is not known there. It redacts, because without the personal data there is no reason to block.
    """
    guards = [guard for guard in (*guards, get_pii_guard_config()) if guard]
    on = [guard for guard in guards if guard.get("enabled")]
    allowed = [{email.lower() for email in guard.get("whitelisted_emails") or []} for guard in on]
    strictest = {
        "enabled": bool(on),
        "pii_types": list({PIIType(kind): None for guard in on for kind in guard.get("pii_types") or []}),
        "whitelisted_emails": sorted(set.intersection(*allowed)) if allowed else [],
    }
    return with_images_held_back(strictest) if any(map(holds_back_images, guards)) else strictest


def text_to_search_with(text: str, config: dict[str, Any] | None) -> str:
    """What a hosted model may get of a request to find notes or knowledge for it. The address of an image finds nothing.

    It is never refused: without the personal data there is no reason to, and the agent's own model still refuses it.
    """
    text = _IMAGE_ADDRESS.sub("", text)
    guard = guard_in_use(config)
    if not (guard.get("enabled") and guard.get("apply_to_input", True)):
        return text
    redacts = PIIStrategy.REDACT if guard.get("strategy") == PIIStrategy.BLOCK else guard.get("strategy", PIIStrategy.REDACT)
    return _scan_text(text, PIIGuardConfig(**{**guard, "strategy": redacts}))


def text_to_tell(text: str, config: dict[str, Any] | None) -> str:
    """What people may read of a text that only a model was to get, such as what the steps of a plan have found.

    It is scanned also when the guard scans nothing but the input: then the personal data would have been removed on the
    way to that model. Raises ``PIIDetectedError`` when the guard blocks it.
    """
    guard = guard_in_use(config)
    if not (guard.get("enabled") and (guard.get("apply_to_input", True) or guard.get("apply_to_output"))):
        return text
    return _scan_text(text, PIIGuardConfig(**guard))


def output_to_show(config: dict[str, Any] | None) -> Callable[[AIMessage], AIMessage] | None:
    """What people may be shown of a reply of the model of an agent with this guard. None when it is shown as it is.

    The events of a model have its reply before the guard has seen it. What it thought is scanned here too: unlike the
    reply that the agent keeps, this is sent to no model, which could find that its signature no longer fits.
    Raises ``PIIDetectedError`` when the guard blocks it.
    """
    guard = guard_in_use(config)
    if not (guard.get("enabled") and guard.get("apply_to_output")):
        return None
    checked = PIIGuardConfig(**guard)
    return lambda reply: _scan_message(reply, checked, ("text", "thinking"))


def wrap_with_pii_guard(llm: Any, config: dict[str, Any]) -> Any:
    """Wrap *llm* with PII guardrails if the config, or the rule for images, says so."""
    held = holds_back_images(config)
    if not (config.get("enabled") or held):
        return llm

    guard_config = PIIGuardConfig(**{**(config if config.get("enabled") else {}), "hold_back_images": held})
    logger.info(
        "PII guard enabled: strategy=%s, types=%s, input=%s, output=%s, images held back=%s",
        guard_config.strategy.value,
        [t.value for t in guard_config.pii_types],
        guard_config.apply_to_input,
        guard_config.apply_to_output,
        held,
    )
    return PIIGuardedChatModel(llm, guard_config)
