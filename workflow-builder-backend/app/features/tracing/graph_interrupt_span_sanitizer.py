"""Normalize LangGraph human-in-the-loop interrupts in exported traces.

LangGraph raises ``GraphInterrupt`` when ``interrupt()`` runs (e.g. tool guard
approval). OpenTelemetry instrumentation records that as a span error even
though the application handles it as an expected pause. This module wraps the
configured ``SpanExporter`` so spans that only failed due to ``GraphInterrupt``
are exported with OK status and without the misleading exception event.

It also takes every text out of the spans of a ``private_scope``, and of what
ends later in the same trace: the spans around them repeat the messages.
"""

from __future__ import annotations

from typing import Any, Sequence, Set

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.semconv.attributes.exception_attributes import (
    EXCEPTION_MESSAGE,
    EXCEPTION_TYPE,
)
from opentelemetry.trace.status import Status, StatusCode

from app.features.tracing.tracing_projects import PRIVATE

_TAGS = "tag.tags"
_MOST_TRACES = 10_000
# Whatever is not here may be a text, or a part of one.
_WITHOUT_TEXT = frozenset({
    _TAGS, "openinference.span.kind", "openinference.project.name", "llm.model_name", "llm.provider", "llm.system",
    "tool.name", "session.id", "toolkit.from_memory", "toolkit.not_configured", "chat.status", "chat.refused_with",
    "error.type",
})
_NUMBERS = ("llm.token_count.", "llm.cost.")


class GraphInterruptSanitizingExporter(SpanExporter):
    """Delegates to ``inner`` after rewriting GraphInterrupt-only error spans."""

    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner
        self._private: dict[int, None] = {}  # traces, the oldest first

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        sanitized = tuple(_without_texts(s) if self._is_private(s) else _maybe_sanitize_span(s) for s in spans)
        return self._inner.export(sanitized)

    def _is_private(self, span: ReadableSpan) -> bool:
        trace = span.context.trace_id
        if PRIVATE in ((span.attributes or {}).get(_TAGS) or ()):
            self._private[trace] = None
            while len(self._private) > _MOST_TRACES:
                del self._private[next(iter(self._private))]
        return trace in self._private

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._inner.force_flush(timeout_millis)


def _event_attr(event: Any, key: str) -> str:
    attrs = getattr(event, "attributes", None) or {}
    try:
        val = attrs.get(key)
    except TypeError:
        val = None
    if val is None and hasattr(attrs, "__getitem__"):
        try:
            # Stable semantic convention keys
            alt = "exception.type" if key == EXCEPTION_TYPE else "exception.message"
            val = attrs.get(alt)
        except Exception:
            val = None
    return str(val or "")


def _is_graph_interrupt_exception_event(event: Any) -> bool:
    if getattr(event, "name", "") != "exception":
        return False
    exc_type = _event_attr(event, EXCEPTION_TYPE).lower()
    exc_msg = _event_attr(event, EXCEPTION_MESSAGE).lower()
    if "graphinterrupt" in exc_type:
        return True
    if "graphinterrupt" in exc_msg:
        return True
    return False


def _remaining_exception_events(events: Sequence[Any]) -> bool:
    for e in events:
        if getattr(e, "name", "") == "exception" and not _is_graph_interrupt_exception_event(e):
            return True
    return False


def _resolve_status_after_filter(
    original: ReadableSpan,
    filtered_events: tuple[Any, ...],
) -> Status:
    prev = original.status
    if prev.status_code != StatusCode.ERROR:
        return prev
    had_gi = any(_is_graph_interrupt_exception_event(e) for e in original.events)
    if _remaining_exception_events(filtered_events):
        return prev
    desc = (prev.description or "").lower()
    if had_gi or "graphinterrupt" in desc:
        return Status(StatusCode.OK)
    return prev


def _without_texts(span: ReadableSpan) -> ReadableSpan:
    return _copy(
        span, events=(), status=Status(_maybe_sanitize_span(span).status.status_code),
        attributes={
            key: value for key, value in (span.attributes or {}).items()
            if key in _WITHOUT_TEXT or key.startswith(_NUMBERS)
        },
    )


def _maybe_sanitize_span(span: ReadableSpan) -> ReadableSpan:
    filtered_events = tuple(
        e for e in span.events if not _is_graph_interrupt_exception_event(e)
    )
    new_status = _resolve_status_after_filter(span, filtered_events)
    if (
        new_status.status_code == span.status.status_code
        and filtered_events == tuple(span.events)
    ):
        return span

    attributes = dict(span.attributes) if span.attributes else None
    return _copy(span, attributes=attributes, events=filtered_events, status=new_status)


def _copy(span: ReadableSpan, *, attributes: dict[str, Any] | None, events: tuple[Any, ...], status: Status) -> ReadableSpan:
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=attributes,
        events=events,
        links=tuple(span.links),
        kind=span.kind,
        status=status,
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


def _wrap_exporter_on_processor(proc: Any) -> None:
    exporter = getattr(proc, "span_exporter", None)
    if exporter is None or not callable(getattr(exporter, "export", None)):
        return
    if isinstance(exporter, GraphInterruptSanitizingExporter):
        return
    wrapped = GraphInterruptSanitizingExporter(exporter)

    # OpenTelemetry SDK >= 1.34: BatchSpanProcessor exposes span_exporter as a
    # read-only property; the delegate lives on _batch_processor._exporter.
    batch = getattr(proc, "_batch_processor", None)
    if batch is not None and hasattr(batch, "_exporter"):
        setattr(batch, "_exporter", wrapped)
        return

    try:
        proc.span_exporter = wrapped
    except AttributeError:
        return


def _wrap_processors_recursive(proc: Any, seen: Set[int]) -> None:
    pid = id(proc)
    if pid in seen:
        return
    seen.add(pid)

    if isinstance(proc, (SimpleSpanProcessor, BatchSpanProcessor)):
        _wrap_exporter_on_processor(proc)
        return

    nested = getattr(proc, "_span_processors", None)
    if nested:
        for child in nested:
            _wrap_processors_recursive(child, seen)


def wrap_tracer_provider_exporters(tracer_provider: Any) -> None:
    """Wrap OTLP (or any) span exporters on *tracer_provider* if present.

    Safe to call when tracing is disabled or the provider is not the SDK
    implementation (no-op).
    """
    asp = getattr(tracer_provider, "_active_span_processor", None)
    if asp is None:
        return
    _wrap_processors_recursive(asp, set())
