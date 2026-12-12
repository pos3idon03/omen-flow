"""Custom exception classes for the workflow builder."""


class WorkflowBuilderError(Exception):
    """Base exception for all workflow builder errors."""

    def __init__(self, message: str, status_code: int = 500):
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


OUT_OF_DATE_MESSAGE = "This request is out of date, so nothing was approved."


class ApprovalOutOfDateError(WorkflowBuilderError):
    """The answered pause is no longer the one the workflow waits at."""

    def __init__(self) -> None:
        super().__init__(OUT_OF_DATE_MESSAGE, status_code=409)


class ConversationRefusedError(WorkflowBuilderError):
    """A message was refused before anything changed. The text is meant for its sender."""


class ReviewerRequiredError(ConversationRefusedError):
    """Someone tried to continue a run that only a reviewer may continue."""

    def __init__(self) -> None:
        super().__init__(
            "This is waiting for a reviewer's approval. It will continue once they answer.",
            status_code=409,
        )


class NoQuestionError(ConversationRefusedError):
    """Someone answered, but the run does not wait for an answer."""

    def __init__(self) -> None:
        super().__init__(
            "There is no question waiting for an answer. Send a new message to continue.",
            status_code=409,
        )


class ThreadBusyError(ConversationRefusedError):
    """The thread already has a run."""

    def __init__(self) -> None:
        super().__init__("This conversation is still working on your last message.", status_code=409)


class RunLockUnavailableError(ConversationRefusedError):
    """Redis cannot say whether the thread is free."""

    def __init__(self) -> None:
        super().__init__(
            "This cannot be started right now. Please try again in a moment.", status_code=503,
        )


class RunLockLostError(WorkflowBuilderError):
    """A run was stopped because another one may have started on its thread."""

    def __init__(self) -> None:
        super().__init__(
            "This was stopped because of a connection problem. Please try again.", status_code=503,
        )


class WorkflowNotFoundError(WorkflowBuilderError):
    def __init__(self, workflow_id: str):
        super().__init__(f"Workflow '{workflow_id}' not found", status_code=404)


class NodeNotFoundError(WorkflowBuilderError):
    def __init__(self, node_id: str):
        super().__init__(f"Node '{node_id}' not found", status_code=404)


class EdgeNotFoundError(WorkflowBuilderError):
    def __init__(self, edge_id: str):
        super().__init__(f"Edge '{edge_id}' not found", status_code=404)


class LLMConfigNotFoundError(WorkflowBuilderError):
    def __init__(self, config_id: str):
        super().__init__(f"LLM config '{config_id}' not found", status_code=404)


class ToolNotFoundError(WorkflowBuilderError):
    def __init__(self, tool_id: str):
        super().__init__(f"Tool '{tool_id}' not found", status_code=404)


class PromptNotFoundError(WorkflowBuilderError):
    def __init__(self, prompt_id: str):
        super().__init__(f"Prompt '{prompt_id}' not found", status_code=404)


class DepartmentNotFoundError(WorkflowBuilderError):
    def __init__(self, department_id: str):
        super().__init__(f"Department '{department_id}' not found", status_code=404)


class JobPositionNotFoundError(WorkflowBuilderError):
    def __init__(self, position_id: str):
        super().__init__(f"Job position '{position_id}' not found", status_code=404)


class WorkflowCompilationError(WorkflowBuilderError):
    def __init__(self, message: str):
        super().__init__(f"Compilation failed: {message}", status_code=400)


class WorkflowExecutionError(WorkflowBuilderError):
    def __init__(self, message: str):
        super().__init__(f"Execution failed: {message}", status_code=500)


class InvalidNodeConfigError(WorkflowBuilderError):
    def __init__(self, node_type: str, detail: str):
        super().__init__(f"Invalid config for node type '{node_type}': {detail}", status_code=400)


class InvalidEdgeError(WorkflowBuilderError):
    def __init__(self, detail: str):
        super().__init__(f"Invalid edge: {detail}", status_code=400)


class LLMConnectionError(WorkflowBuilderError):
    def __init__(self, detail: str):
        super().__init__(f"LLM connection failed: {detail}", status_code=502)


class DatabaseConnectionError(WorkflowBuilderError):
    def __init__(self, detail: str):
        super().__init__(f"Database connection failed: {detail}", status_code=503)


class TriggerNotFoundError(WorkflowBuilderError):
    def __init__(self, identifier: str):
        super().__init__(f"Trigger '{identifier}' not found", status_code=404)


class TriggerActivationError(WorkflowBuilderError):
    def __init__(self, detail: str):
        super().__init__(f"Trigger activation failed: {detail}", status_code=400)


class PIIDetectedError(WorkflowBuilderError):
    """Raised when PII is detected and the strategy is ``block``."""

    def __init__(self, pii_types: list[str]):
        types_str = ", ".join(pii_types)
        super().__init__(
            f"PII detected and blocked ({types_str}). "
            "Please remove personal information and try again.",
            status_code=400,
        )


class RateLimitExceededError(WorkflowBuilderError):
    """Raised when a channel exceeds its trigger rate limit."""

    def __init__(self, channel_id: str):
        super().__init__(
            f"Rate limit exceeded for channel '{channel_id}'",
            status_code=429,
        )


class BackpressureError(WorkflowBuilderError):
    """Raised when the job queue depth exceeds the backpressure threshold."""

    def __init__(self) -> None:
        super().__init__(
            "Service overloaded — trigger queue is full, try again later",
            status_code=503,
        )


class RunStoppedError(Exception):
    """The user stopped a run. The run itself has ended when this is raised."""
