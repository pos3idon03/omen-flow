"""Request/Response DTOs for chat history persistence endpoints."""

from typing import Annotated, Any, Literal, Optional

from pydantic import AfterValidator, BaseModel, Field

from app.features.workflow.turn_results import MESSAGE_TYPES, SERVER_KEYS, ClientMessageType


ConversationType = Literal["workflow", "agent", "free_planning"]


class CreateConversationRequest(BaseModel):
    """Start a new chat conversation."""

    title: str = Field(
        default="New Chat",
        description="Display title for the conversation.",
        examples=["Q3 Budget Review"],
    )
    mode: Literal["manual", "auto"] = Field(
        ...,
        description="Conversation mode. Allowed values: 'manual', 'auto'.",
        examples=["manual"],
    )
    workflow_id: Optional[str] = Field(
        default=None,
        description="UUID of the workflow to attach to the conversation (auto mode).",
        examples=["b3f1a2c4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    job_position_id: Optional[str] = Field(
        default=None,
        description="UUID of the job position that triggered this conversation.",
    )
    conversation_type: Optional[ConversationType] = Field(
        default=None,
        description="Type of conversation. Allowed values: 'workflow', 'agent', 'free_planning'.",
    )
    initial_query: Optional[str] = Field(
        default=None,
        description="The first user query that started this conversation.",
    )
    agent_id: Optional[str] = Field(
        default=None,
        description="UUID of the standalone agent used in this conversation.",
    )


class UpdateConversationRequest(BaseModel):
    """Partial update for an existing conversation. Only supplied fields are changed."""

    title: Optional[str] = Field(
        default=None,
        description="Updated display title.",
        examples=["Q3 Budget Review – Final"],
    )
    thread_id: Optional[str] = Field(
        default=None,
        description="LangGraph thread ID to associate with this conversation.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    workflow_id: Optional[str] = Field(
        default=None,
        description="UUID of the workflow to attach or change.",
        examples=["b3f1a2c4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    job_position_id: Optional[str] = Field(
        default=None,
        description="UUID of the job position that triggered this conversation.",
    )
    conversation_type: Optional[ConversationType] = Field(
        default=None,
        description="Type of conversation. Allowed values: 'workflow', 'agent', 'free_planning'.",
    )
    initial_query: Optional[str] = Field(
        default=None,
        description="The first user query that started this conversation.",
    )
    agent_id: Optional[str] = Field(
        default=None,
        description="UUID of the standalone agent used in this conversation.",
    )


class ConversationResponse(BaseModel):
    """Full representation of a chat conversation."""

    id: str = Field(
        description="Unique conversation identifier.",
        examples=["c3d4e5f6-a7b8-4c9d-0e1f-2a3b4c5d6e7f"],
    )
    title: str = Field(
        description="Display title of the conversation.",
        examples=["Q3 Budget Review"],
    )
    mode: str = Field(
        description="Conversation mode. Values: 'manual', 'auto'.",
        examples=["manual"],
    )
    workflow_id: Optional[str] = Field(
        default=None,
        description="UUID of the attached workflow, or null if none.",
        examples=["b3f1a2c4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    thread_id: Optional[str] = Field(
        default=None,
        description="LangGraph thread ID, or null if not yet created.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    created_at: str = Field(
        description="ISO-8601 creation timestamp.",
        examples=["2025-04-21T10:30:00Z"],
    )
    job_position_id: Optional[str] = Field(
        default=None,
        description="UUID of the job position that triggered this conversation.",
    )
    conversation_type: Optional[str] = Field(
        default=None,
        description="Type of conversation: 'workflow', 'agent', or 'free_planning'.",
    )
    initial_query: Optional[str] = Field(
        default=None,
        description="The first user query that started this conversation.",
    )
    agent_id: Optional[str] = Field(
        default=None,
        description="UUID of the standalone agent used in this conversation.",
    )
    running_run_id: Optional[str] = Field(
        default=None,
        description="The run that is queued or at work for the conversation, as the lists know it.",
    )


def _without_server_keys(metadata: dict[str, Any] | None) -> dict[str, Any] | None:
    if found := sorted(set(metadata or {}) & set(SERVER_KEYS)):
        raise ValueError(f"only the server writes {', '.join(found)}")
    return metadata


ClientMetadata = Annotated[Optional[dict[str, Any]], AfterValidator(_without_server_keys)]


class CloseQuestionRequest(BaseModel):
    """Leave a question without an answer."""

    reason: str = Field(
        ..., min_length=1, max_length=2000, description="Why nobody can answer it any more. It is shown with the question.",
        examples=["You left this question."],
    )


class UpdateMessageRequest(BaseModel):
    """Partial update for an existing message."""

    response: Optional[str] = Field(
        default=None,
        description="Updated assistant/system response text.",
    )
    workflow_name: Optional[str] = Field(
        default=None,
        description="Name of the workflow that produced this response.",
        examples=["Customer Support Agent"],
    )
    message_type: Optional[ClientMessageType] = Field(
        default=None,
        description="Updated message type. Only the server says 'pending'.",
        examples=["exchange"],
    )
    metadata: ClientMetadata = Field(
        default=None,
        description="Arbitrary metadata dict. Common keys: 'tokens', 'latency_ms', 'model'. The server keeps its own.",
    )


class CreateMessageRequest(BaseModel):
    """Append a new message (user query + assistant response) to a conversation."""

    query: str = Field(
        ...,
        description="The user message.",
        examples=["What were last quarter's expenses?"],
    )
    response: str = Field(
        ...,
        description="The assistant/system response.",
        examples=["Last quarter's total expenses were $142,000."],
    )
    workflow_name: Optional[str] = Field(
        default=None,
        description="Name of the workflow that generated the response.",
        examples=["Finance Assistant"],
    )
    message_type: ClientMessageType = Field(
        default="exchange",
        description="Message type. Only the server says 'pending'.",
        examples=["exchange"],
    )
    metadata: ClientMetadata = Field(
        default=None,
        description="Arbitrary metadata dict. Common keys: 'tokens', 'latency_ms', 'model'. The server keeps its own.",
    )


class MessageResponse(BaseModel):
    """Full representation of a stored chat message."""

    id: str = Field(
        description="Unique message identifier.",
        examples=["d4e5f6a7-b8c9-4d0e-f1a2-b3c4d5e6f7a8"],
    )
    chat_id: str = Field(
        description="UUID of the parent conversation.",
        examples=["c3d4e5f6-a7b8-4c9d-0e1f-2a3b4c5d6e7f"],
    )
    query: str = Field(
        description="The user message.",
        examples=["What were last quarter's expenses?"],
    )
    response: str = Field(
        description="The assistant/system response.",
        examples=["Last quarter's total expenses were $142,000."],
    )
    order_number: int = Field(
        description="1-based position of this message in the conversation.",
        examples=[1],
    )
    workflow_name: Optional[str] = Field(
        default=None,
        description="Name of the workflow that generated the response.",
        examples=["Finance Assistant"],
    )
    message_type: str = Field(
        default="exchange",
        description=f"What came of it: one of {', '.join(sorted(MESSAGE_TYPES))}.",
        examples=["exchange"],
    )
    metadata: Optional[dict[str, Any]] = Field(
        default=None,
        description="Arbitrary metadata dict. Common keys: 'tokens', 'latency_ms', 'model'.",
    )
    created_at: str = Field(
        description="ISO-8601 creation timestamp.",
        examples=["2025-04-21T10:30:00Z"],
    )


class PaginatedMessagesResponse(BaseModel):
    """Cursor-paginated list of messages for a conversation."""

    messages: list[MessageResponse] = Field(
        description="Message entries ordered by order_number.",
    )
    has_more: bool = Field(
        description="Whether additional older messages exist beyond this page.",
        examples=[True],
    )


class UnifiedThreadResponse(BaseModel):
    """A single thread entry for the unified threads table view."""

    id: str
    job_role_name: Optional[str] = None
    conversation_type: str
    title: str
    query: Optional[str] = None
    created_at: str
    kind: str = Field(description="Source: 'chat' or 'deep_agent'.")
    entity_name: Optional[str] = Field(
        default=None,
        description="Display name of the agent or workflow. 'Free Planning' / 'Deep Agent' for those types.",
    )
    running_run_id: Optional[str] = Field(
        default=None,
        description="The run that is queued or at work for it. Always null for a thread of the deep agent.",
    )


class PaginatedThreadsResponse(BaseModel):
    """Paginated unified threads list."""

    threads: list[UnifiedThreadResponse]
    total: int
    has_more: bool
