"""Enumerations defined in the UML architecture."""

from enum import Enum


class Format(str, Enum):
    MARKDOWN = "markdown"
    JSON = "json"
    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"


class Capability(str, Enum):
    READ_ONLY = "read_only"
    ACTIONABLE = "actionable"


class RouterType(str, Enum):
    RULE = "rule"
    DECISION = "decision"
    PLAN = "plan"  # only of the engine, behind a supervisor


class LLMStatus(str, Enum):
    BETA = "beta"
    PRODUCTION = "production"
    DEPRECATED = "deprecated"
    OPEN_SOURCE = "open_source"


class LLMType(str, Enum):
    READ_ONLY = "read_only"
    EMBEDDING = "embedding"
    AUDIO = "audio"
    VIDEO = "video"
    CODE = "code"
    REASONING = "reasoning"
    ACTION = "action"
    VISION = "vision"
    IMAGE_GENERATION = "image_generation"
    OCR = "ocr"
    DECISION = "decision"


class TransportType(str, Enum):
    HTTP = "http"
    SSE = "sse"
    STDIO = "stdio"


class AuthMethod(str, Enum):
    NONE = "none"
    BEARER = "bearer"
    API_KEY_QUERY = "api_key_query"
    OAUTH = "oauth"  # each person signs in with an account of their own
    COMPOSIO = "composio"  # the same, through Composio: see ``connected_apps``


class ToolType(str, Enum):
    MCP = "mcp"
    LANGCHAIN = "langchain"


class TriggerService(str, Enum):
    CHAT = "chat"
    TELEGRAM = "telegram"
    SLACK = "slack"


class ApprovalMode(str, Enum):
    INPUT = "input"


class ExecutionMode(str, Enum):
    SOLO = "solo"
    PLAN_EXECUTE = "plan_execute"
    CREW = "crew"
    DEBATE = "debate"
    CODE_EXEC = "code_exec"
