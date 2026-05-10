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
    SEMANTIC = "semantic"
    CLASSIFIER = "classifier"
    PLAN = "plan"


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


class TransportType(str, Enum):
    HTTP = "http"
    GRPC = "grpc"


class AuthMethod(str, Enum):
    NONE = "none"
    BEARER = "bearer"
    API_KEY_QUERY = "api_key_query"


class ToolType(str, Enum):
    MCP = "mcp"
    LANGCHAIN = "langchain"
    LIBRARY = "library"
    NANGO = "nango"


class TriggerService(str, Enum):
    CHAT = "chat"
    GMAIL = "gmail"
    OUTLOOK = "outlook"
    TELEGRAM = "telegram"
    WHATSAPP = "whatsapp"
    GOOGLE_CALENDAR = "google_calendar"


class ApprovalMode(str, Enum):
    INPUT = "input"


class ExecutionMode(str, Enum):
    SOLO = "solo"
    PLAN_EXECUTE = "plan_execute"
    CREW = "crew"
    DEBATE = "debate"
    CODE_EXEC = "code_exec"
