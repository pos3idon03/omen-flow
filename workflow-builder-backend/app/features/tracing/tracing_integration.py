"""Phoenix-based observability and tracing integration.

Replaces the former LangSmith integration with Arize Phoenix, using
OpenTelemetry auto-instrumentation for LangChain / LangGraph.
"""

import os

from app.utils.logger import get_logger

logger = get_logger(__name__)

_tracing_enabled: bool = False
_collector_endpoint: str | None = None


def init_tracing() -> tuple[bool, str | None]:
    """Configure Phoenix tracing from environment variables.

    Reads ``PHOENIX_ENABLED`` and ``PHOENIX_COLLECTOR_ENDPOINT`` to
    decide whether to register a ``TracerProvider`` that sends spans
    to the self-hosted Phoenix instance via OTLP/gRPC.

    Returns ``(enabled, endpoint)``.
    """
    global _tracing_enabled, _collector_endpoint

    enabled = os.getenv("PHOENIX_ENABLED", "false").lower() in ("true", "1", "yes")

    if not enabled:
        _tracing_enabled = False
        _collector_endpoint = None
        logger.info("Phoenix tracing disabled")
        return False, None

    endpoint = os.getenv("PHOENIX_COLLECTOR_ENDPOINT", "http://phoenix:4317")

    try:
        from app.features.tracing.graph_interrupt_span_sanitizer import (
            wrap_tracer_provider_exporters,
        )
        from app.features.tracing.span_projects import ProjectOfScope
        from phoenix.otel import register

        tracer_provider = register(
            project_name="workflows-orchestrator",
            endpoint=endpoint,
            batch=True,
            auto_instrument=True,
        )
        # Else Phoenix takes the processor away that sends the spans.
        tracer_provider.add_span_processor(ProjectOfScope(), replace_default_processor=False)
        wrap_tracer_provider_exporters(tracer_provider)
        _tracing_enabled = True
        _collector_endpoint = endpoint
        logger.info("Phoenix tracing enabled. Endpoint: %s", endpoint)
    except Exception:
        _tracing_enabled = False
        _collector_endpoint = None
        logger.warning("Failed to initialise Phoenix tracing", exc_info=True)

    return _tracing_enabled, _collector_endpoint


def is_tracing_enabled() -> bool:
    """Return whether Phoenix tracing was activated at startup."""
    return _tracing_enabled


def flush_traces(timeout_ms: int = 5000) -> None:
    """Flush pending spans to ensure Phoenix has all data before evaluation."""
    if not _tracing_enabled:
        return
    try:
        from opentelemetry import trace as trace_api

        provider = trace_api.get_tracer_provider()
        if hasattr(provider, "force_flush"):
            provider.force_flush(timeout_ms)
    except Exception as exc:
        logger.warning("Trace flush failed: %s", exc)
