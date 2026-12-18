"""Structured logging setup for the workflow builder."""

import logging
import sys
import warnings


class _SchemaKeyFilter(logging.Filter):
    """Suppress Google AI warnings about unsupported JSON-schema keys.

    Pydantic v2 emits ``additionalProperties`` in generated schemas which
    the Google GenAI SDK ignores safely.  The library logs a WARNING for
    every such key per call, cluttering output without actionable information.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        return "is not supported in schema, ignoring" not in record.getMessage()


def _suppress_pydantic_serialization_noise() -> None:
    """Silence harmless Pydantic v2 serialization warnings from LangChain.

    ``langchain-litellm`` returns ``ChatGeneration`` / ``AIMessage`` objects
    that don't match the exact discriminated-union types LangChain-core's
    Pydantic models declare (``Generation``, ``GenerationChunk``, etc.).
    Serialization succeeds but Pydantic emits a ``UserWarning`` per mismatch,
    flooding logs with no actionable information.
    """
    warnings.filterwarnings(
        "ignore",
        message=r"Pydantic serializer warnings:",
        category=UserWarning,
        module=r"pydantic\.main",
    )


def setup_logging(level: int = logging.INFO) -> None:
    """Configure root logger with structured formatting."""
    _suppress_pydantic_serialization_noise()

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(level)
    if not root.handlers:
        root.addHandler(handler)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    # Logs errors with the address, and the key of a server can stand in it. The app gets the error too.
    logging.getLogger("mcp.client.streamable_http").setLevel(logging.CRITICAL)
    logging.getLogger("mcp.client.sse").setLevel(logging.CRITICAL)

    _schema_logger_names = [
        "langchain_google_genai._function_utils",
        "langchain_google_vertexai.functions_utils",
    ]
    for _logger_name in _schema_logger_names:
        _lgr = logging.getLogger(_logger_name)
        if not any(isinstance(f, _SchemaKeyFilter) for f in _lgr.filters):
            _lgr.addFilter(_SchemaKeyFilter())


def get_logger(name: str) -> logging.Logger:
    setup_logging()
    return logging.getLogger(name)
