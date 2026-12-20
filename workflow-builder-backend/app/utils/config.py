"""Environment configuration helpers with type-safe parsing."""

import os
from typing import Any
from urllib.parse import urlsplit

from app.utils.logger import get_logger

logger = get_logger(__name__)


def get_env(key: str, default: str = "") -> str:
    return os.getenv(key, default)


def get_env_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def get_env_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def get_env_bool(key: str, default: bool = False) -> bool:
    raw = os.getenv(key)
    if raw is None:
        return default
    return raw.strip().lower() in ("true", "1", "yes")


def get_cors_origins() -> list[str]:
    """Other sites that may call the API from a browser (comma-separated ``CORS_ORIGINS``). Empty: none."""
    return [o.strip() for o in get_env("CORS_ORIGINS").split(",") if o.strip()]


def get_checkpoint_connect_timeout() -> int:
    """Connection timeout in seconds for checkpoint/memory DB. Default 15; set CHECKPOINT_CONNECT_TIMEOUT to override."""
    return max(5, get_env_int("CHECKPOINT_CONNECT_TIMEOUT", 15))


DEFAULT_LLM_MODEL = "ollama/llama3.2:3b"
DEFAULT_OLLAMA_API_BASE = "http://ollama:11434"


def get_llm_api_base(model: str) -> str:
    """Return the API base URL for *model*, or ``""`` for hosted providers.

    ``LLM_API_BASE`` wins when set. Otherwise Ollama models use
    ``OLLAMA_API_BASE`` (default: the ``ollama`` compose service). Hosted
    providers (gemini, openai, ...) need no base URL.
    """
    explicit = get_env("LLM_API_BASE")
    if explicit:
        return explicit
    if model.lower().startswith("ollama"):
        return get_env("OLLAMA_API_BASE", DEFAULT_OLLAMA_API_BASE)
    return ""


def get_model_servers() -> list[str]:
    """Addresses of model servers that belong to this installation, set by whoever runs it."""
    return [a for a in (get_env("LLM_API_BASE"), get_env("OLLAMA_API_BASE", DEFAULT_OLLAMA_API_BASE)) if a]


def get_llm_config() -> dict[str, Any]:
    """LLM configuration from environment variables.

    Defaults to a local Ollama model so the stack works without any
    hosted-provider API key. Set ``LLM_MODEL`` (e.g. ``gemini/gemini-2.5-flash``)
    plus the provider's key to use a hosted model instead.
    """
    model = get_env("LLM_MODEL", DEFAULT_LLM_MODEL)
    config: dict[str, Any] = {
        "model": model,
        "temperature": get_env_float("LLM_TEMPERATURE", 0.0),
        "model_kwargs": {
            "top_p": get_env_float("LLM_TOP_P", 1.0),
            "max_tokens": get_env_int("LLM_MAX_TOKENS", 16384),
        },
    }
    api_base = get_llm_api_base(model)
    if api_base:
        config["api_base"] = api_base
    return config


async def get_system_llm_config_with_fallback() -> dict[str, Any]:
    """Try system settings DB first, then fall back to env-based config.

    Intended for non-workflow services that need an LLM config
    (routing agent fallback, planner, etc.).
    """
    try:
        from app.features.settings.settings_manager import get_system_llm_config
        return await get_system_llm_config("primary")
    except Exception:
        return get_llm_config()


def get_slack_api_url() -> str:
    """Where Slack's Web API answers. ``SLACK_API_URL`` is for tests with a stand-in, never a user's choice."""
    return (get_env("SLACK_API_URL") or "https://slack.com/api").rstrip("/")


def get_telegram_api_url() -> str:
    """Where Telegram's Bot API answers. ``TELEGRAM_API_URL`` is for tests with a stand-in, never a user's choice."""
    return (get_env("TELEGRAM_API_URL") or "https://api.telegram.org").rstrip("/")


def get_llm_idle_seconds() -> float:
    """How long a model may send nothing while it replies, in seconds. Set LLM_IDLE_TIMEOUT_SECONDS.

    Default 300, as long as a whole answer could take before: some models send nothing until they are done.
    """
    return max(1.0, get_env_float("LLM_IDLE_TIMEOUT_SECONDS", 300))


def capped_iterations(asked: int) -> int:
    """The rounds an agent may take: what its config asks for, but at most ``AGENT_MAX_ITERATIONS`` (default 100)."""
    cap = max(1, get_env_int("AGENT_MAX_ITERATIONS", 100))
    if asked > cap:
        logger.warning("An agent asks for %d rounds, AGENT_MAX_ITERATIONS allows %d", asked, cap)
    return min(asked, cap)


def get_tool_timeout() -> int:
    """Per-tool execution timeout in seconds. Default 60; set TOOL_TIMEOUT to override."""
    return max(5, get_env_int("TOOL_TIMEOUT", 60))


def get_checked_tool_timeout() -> int:
    """The same for a tool whose claims a model compares with the material before it writes a file.

    At most 75 of these seconds are for that (``claims.check``), and the rest is for the file."""
    return max(120, get_tool_timeout())


def get_mcp_call_timeout() -> int:
    """Seconds until a call of an MCP tool is given up, longer than any agent waits for it. The MCP library itself can wait
    forever for an answer whose connection has ended."""
    return max(300, get_checked_tool_timeout() + 30)


def get_max_tool_result_chars() -> int:
    """Maximum characters for a single tool result. Default 50000; set MAX_TOOL_RESULT_CHARS to override."""
    return max(1000, get_env_int("MAX_TOOL_RESULT_CHARS", 50_000))


def get_pdf_ocr_max_pages() -> int:
    """How many pages of one PDF a model reads, each with a call. Default 50; set PDF_OCR_MAX_PAGES to override."""
    return max(1, get_env_int("PDF_OCR_MAX_PAGES", 50))


def get_download_file_wait_retries() -> int:
    """Retries when the shared-volume file is not yet visible. Default 1: every wait is lost when nobody made the file."""
    return max(0, get_env_int("DOWNLOAD_FILE_WAIT_RETRIES", 1))


def get_download_file_wait_base_seconds() -> float:
    """Base backoff (seconds) between file-wait retries. Default 1.0."""
    return max(0.1, get_env_float("DOWNLOAD_FILE_WAIT_BASE_SECONDS", 1.0))


def get_code_exec_config() -> dict[str, Any]:
    """Default code-execution configuration from environment variables."""
    return {
        "language": get_env("CODE_EXEC_LANGUAGE", "python"),
        "timeout_seconds": get_env_int("CODE_EXEC_DEFAULT_TIMEOUT", 30),
        "max_executions": get_env_int("CODE_EXEC_MAX_EXECUTIONS", 5),
        "allowed_packages": [
            p.strip()
            for p in get_env("CODE_EXEC_ALLOWED_PACKAGES", "").split(",")
            if p.strip()
        ],
    }


def sandbox_has_network() -> bool:
    """Whether the operator let the sandboxes reach the network. Off by default, as in the sandbox service."""
    return get_env("SANDBOX_NETWORK", "none").strip().lower() not in ("", "none")


def get_shared_files_dir() -> str:
    """Absolute path to the shared-files volume inside the container.

    Every MCP that needs file exchange mounts the same Docker volume at its
    own internal path.  This returns the *backend's* mount point so callers
    never hardcode the path themselves.
    """
    return get_env("SHARED_FILES_DIR", "/app/data/shared")


def keeps_files_itself() -> bool:
    """Whether the backend stores files itself: with the local database, whose gateway has no file storage."""
    return urlsplit(get_env("SUPABASE_URL")).hostname == "supabase-gateway"


def get_file_storage_dir() -> str:
    """Absolute path to the volume where the backend and the worker keep files, see ``keeps_files_itself``."""
    return get_env("FILE_STORAGE_DIR", "/app/data/files")


def get_documents_reader_url() -> str:
    """Address of the documents-reader, which keeps PDF and Word files and reads images.

    The compose service by default. ``DOCUMENTS_READER_URL=""`` turns it off.
    """
    return get_env("DOCUMENTS_READER_URL", "http://documents-reader:8030").rstrip("/")


def get_auth_gateway_url() -> str:
    """Address of the auth-gateway, as this process reaches it. The compose service by default."""
    return get_env("AUTH_GATEWAY_URL", "http://auth-gateway:8100").rstrip("/")


def get_markitdown_shared_dir() -> str:
    """Path where the MarkItDown MCP container mounts the shared-files volume.

    Used to build file URIs that the MarkItDown MCP can resolve when the
    agent needs to convert a template file at runtime.
    """
    return get_env("MARKITDOWN_SHARED_DIR", "/workdir")


def get_pii_guard_config() -> dict[str, Any]:
    """PII guardrail configuration from environment variables."""
    from app.models.pii import PIIGuardConfig, PIIStrategy, PIIType

    enabled = get_env_bool("PII_GUARD_ENABLED", False)
    strategy_raw = get_env("PII_GUARD_STRATEGY", "redact").lower()
    try:
        strategy = PIIStrategy(strategy_raw)
    except ValueError:
        strategy = PIIStrategy.REDACT

    types_raw = get_env("PII_GUARD_TYPES", "email,credit_card,phone,ssn,ip,api_key")
    pii_types: list[PIIType] = []
    for t in types_raw.split(","):
        t = t.strip()
        try:
            pii_types.append(PIIType(t))
        except ValueError:
            pass
    if not pii_types:
        pii_types = list(PIIType)

    return PIIGuardConfig(
        enabled=enabled,
        strategy=strategy,
        pii_types=pii_types,
        apply_to_input=get_env_bool("PII_GUARD_INPUT", True),
        apply_to_output=get_env_bool("PII_GUARD_OUTPUT", False),
        hold_back_images=get_env_bool("PII_GUARD_HOLD_BACK_IMAGES", False),
    ).model_dump()
