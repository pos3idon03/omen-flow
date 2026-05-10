"""DTOs for the LLM Compare streaming endpoint."""

from pydantic import BaseModel, Field

from app.dtos.attachment_dto import AttachmentPayload


class LLMCompareRequest(BaseModel):
    llm_config_id: str = Field(..., description="UUID of the LLM config to use")
    message: str = Field(..., min_length=1, description="The user query to send")
    system_prompt: str | None = Field(
        None, description="Optional system prompt prepended to the conversation"
    )
    prompt_id: str | None = Field(
        None,
        description="Optional prompt library ID; sections are merged into a system prompt "
        "when system_prompt is not provided",
    )
    attachments: list[AttachmentPayload] | None = Field(
        None, description="Optional file/image attachments for multimodal messages"
    )
    tool_ids: list[str] | None = Field(
        None, description="Optional list of tool UUIDs to bind to the LLM for tool calling"
    )
