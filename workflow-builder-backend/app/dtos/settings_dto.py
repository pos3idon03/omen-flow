"""Request/Response DTOs for system settings endpoints."""

import uuid
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


class UpdateSystemSettingsRequest(BaseModel):
    """Update global system settings (LLM tiers, embedding configs, and Soul identity)."""

    primary_llm_config_id: Optional[str] = Field(
        None,
        description=(
            "ID of the LLM config used as the primary (highest-quality) model. "
            "Used for complex reasoning, routing, and evaluation tasks"
        ),
        examples=["cfg_gpt4o"],
    )
    secondary_llm_config_id: Optional[str] = Field(
        None,
        description=(
            "ID of the LLM config used as the secondary (balanced cost/quality) model. "
            "Used for standard agent responses and tool calls"
        ),
        examples=["cfg_gpt4o_mini"],
    )
    tertiary_llm_config_id: Optional[str] = Field(
        None,
        description=(
            "ID of the LLM config used as the tertiary (fast/cheap) model. "
            "Used for classification, summarisation, and low-stakes tasks"
        ),
        examples=["cfg_gpt35"],
    )
    primary_embedding_config_id: Optional[str] = Field(
        None,
        description="ID of the embedding config used for RAG vector indexing and queries",
        examples=["emb_ada002"],
    )
    secondary_embedding_config_id: Optional[str] = Field(
        None,
        description="ID of a fallback embedding config used when the primary is unavailable",
        examples=["emb_cohere_v3"],
    )
    primary_ocr_llm_config_id: Optional[str] = Field(
        None,
        description=(
            "ID of the LLM config used as the primary OCR model for document "
            "text extraction (e.g. Mistral OCR, vision models)"
        ),
        examples=["cfg_mistral_ocr"],
    )
    secondary_ocr_llm_config_id: Optional[str] = Field(
        None,
        description=(
            "ID of a fallback OCR LLM config used when the primary is unavailable"
        ),
        examples=["cfg_gpt4o_vision"],
    )
    primary_decision_config_id: Optional[str] = Field(
        None,
        description=(
            "ID of the config that answers typed decisions, such as which step a router takes: Jev of TypeSafe "
            "(vendor typesafe, at its own API or any host of it), a config of type decision at OpenRouter, or any "
            "chat model in its place"
        ),
        examples=["cfg_jev"],
    )
    secondary_decision_config_id: Optional[str] = Field(
        None,
        description="ID of the decision model asked when the primary one fails",
        examples=["cfg_gpt4o_mini"],
    )
    decision_confidence_threshold: Optional[float] = Field(
        None,
        ge=0.0,
        le=1.0,
        description="How sure a decision must be, from 0 to 1, before a router acts on it; below it the router takes its fallback",
        examples=[0.6],
    )
    soul_north_star: Optional[str] = Field(
        None,
        description="The organisation's overarching mission or north-star statement injected into all agent system prompts",
        examples=["Deliver world-class customer experiences through empathy and speed"],
    )
    soul_entity_profile: Optional[str] = Field(
        None,
        description="A brief profile describing who or what the AI entity represents (company name, role, persona)",
        examples=["Acme Corp virtual assistant — friendly, knowledgeable, professional"],
    )
    soul_voice_tone_style: Optional[str] = Field(
        None,
        description="Guidance on voice, tone, and writing style used across all workflows",
        examples=["Conversational yet professional; avoid jargon; use short sentences"],
    )
    soul_operational_logic: Optional[str] = Field(
        None,
        description="High-level operational rules or guardrails applied to every workflow (e.g. escalation policy, data handling)",
        examples=["Always escalate billing disputes over $500 to a human agent"],
    )
    soul_cultural_values: Optional[str] = Field(
        None,
        description="Core values and ethical guidelines the AI should embody",
        examples=["Transparency, fairness, privacy-first, inclusivity"],
    )


class SystemSettingsResponse(BaseModel):
    """Current system settings returned by the settings endpoint."""

    id: uuid.UUID = Field(..., description="Settings record unique identifier")
    primary_llm_config_id: Optional[str] = Field(
        None,
        description="Primary (highest-quality) LLM config ID",
    )
    secondary_llm_config_id: Optional[str] = Field(
        None,
        description="Secondary (balanced) LLM config ID",
    )
    tertiary_llm_config_id: Optional[str] = Field(
        None,
        description="Tertiary (fast/cheap) LLM config ID",
    )
    primary_embedding_config_id: Optional[str] = Field(
        None,
        description="Primary embedding config ID for RAG",
    )
    secondary_embedding_config_id: Optional[str] = Field(
        None,
        description="Fallback embedding config ID",
    )
    primary_ocr_llm_config_id: Optional[str] = Field(
        None,
        description="Primary OCR LLM config ID for document text extraction",
    )
    secondary_ocr_llm_config_id: Optional[str] = Field(
        None,
        description="Fallback OCR LLM config ID",
    )
    primary_decision_config_id: Optional[str] = Field(None, description="Primary decision model config ID")
    secondary_decision_config_id: Optional[str] = Field(None, description="Fallback decision model config ID")
    decision_confidence_threshold: float = Field(
        0.6, description="How sure a decision must be before a router acts on it",
    )
    soul_north_star: Optional[str] = Field(
        None,
        description="Organisation north-star mission statement",
    )
    soul_entity_profile: Optional[str] = Field(
        None,
        description="AI entity persona / profile description",
    )
    soul_voice_tone_style: Optional[str] = Field(
        None,
        description="Voice, tone, and writing-style guidance",
    )
    soul_operational_logic: Optional[str] = Field(
        None,
        description="High-level operational rules and guardrails",
    )
    soul_cultural_values: Optional[str] = Field(
        None,
        description="Core values and ethical guidelines",
    )
    created_at: Optional[str] = Field(None, description="ISO-8601 UTC creation timestamp")
    updated_at: Optional[str] = Field(None, description="ISO-8601 UTC last-update timestamp")


class SoulMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


_FormText = Annotated[str, Field(max_length=20_000)]  # more than the agents read, so that a long text can be shortened


class SoulFields(BaseModel):
    """What stands in the form now, saved or not. Empty text for an empty section."""

    model_config = ConfigDict(extra="forbid")

    soul_north_star: _FormText
    soul_entity_profile: _FormText
    soul_voice_tone_style: _FormText
    soul_operational_logic: _FormText
    soul_cultural_values: _FormText


class DraftSoulRequest(BaseModel):
    messages: list[SoulMessage] = Field(
        ..., min_length=1, max_length=40, description="The conversation, oldest first. The last message is of the user",
    )
    fields: SoulFields
    proposed: dict[str, _FormText] = Field(
        default_factory=dict,
        description="The texts of the agent that still wait for approval, by section. Empty for a section that would be cleared",
    )

    @field_validator("proposed")
    @classmethod
    def _only_sections(cls, proposed: dict[str, str]) -> dict[str, str]:
        if not proposed.keys() <= SoulFields.model_fields.keys():
            raise ValueError("Only the sections of the SOUL description can be proposed.")
        return proposed

    @field_validator("messages")
    @classmethod
    def _the_user_speaks_last(cls, messages: list[SoulMessage]) -> list[SoulMessage]:
        if messages[-1].role != "user":
            raise ValueError("The last message must be of the user.")
        return messages


class DraftSoulResponse(BaseModel):
    """An answer of the Soul Agent. Nothing of it is saved."""

    say: str
    fields: Optional[dict[str, str]] = Field(
        None, description="The whole new text of each section that differs from the form with the waiting proposals, empty to clear it. "
        "The text of the form itself when the section goes back to it. Null for a question",
    )
